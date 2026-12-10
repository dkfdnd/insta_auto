"""한 작업실 data 폴더의 성과 요약(읽기 전용). 입구 서버의 성과 비교 화면이 쓴다.

아무 파일도 만들거나 고치지 않는다: SQLite 는 읽기 전용 URI 로만 열고, 없는 파일은 빈 결과로 본다.
결과에는 폴더 경로를 넣지 않는다.

변형 일지(experiment_log)가 있으면 업로드마다 영역별 변형 id 를 붙이고(variants, overlap),
일지 항목마다 같은 계정 안 직전 그룹 대비 D7 조회수 성적표(journal)를 만든다.
variation_guard 는 experiment_log add 의 기본 검사("한 번에 하나")다.
"""

from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
from math import comb
from pathlib import Path
import sqlite3

from .archive_performance import _checkpoints, _observations, read_archive_performance
from .config import Settings
from .experiment_log import AREAS, ExperimentLogError, _utc, attribute, read_entries
from .publication_performance import _saved_accounts, read_publication_history, shortcode_published_at
from .reference_registry import load


BASELINE_POSTS = 10  # 지수 기준: 같은 계정에서 먼저 게시된 최근 최대 10편
BASELINE_MINIMUM = 5  # 이보다 적으면 기준선이 아직 없다
BASELINE_NOTE = "기준선 형성 중"
STALE_HOURS = 48
JOURNAL_MINIMUM = 5  # 변형 그룹의 D7 보유 편수가 이보다 적으면 판단하지 않는다
JOURNAL_TRUSTED = 10  # 이 편수부터 이항 검정으로 판정한다
SIGNIFICANCE = 0.05
GATE_FILE_LIMIT = 1024 * 1024
INSUFFICIENT = "표본 부족 — 판단 금지"


def two_sided_binomial(wins, total):
    """p=0.5 이항 양측 검정의 p값(관측보다 같거나 덜 나올 법한 결과의 확률 합)."""
    if total <= 0:
        return 1.0
    observed = comb(total, wins)
    return min(1.0, sum(comb(total, k) for k in range(total + 1) if comb(total, k) <= observed) / 2 ** total)


def _median(values):
    ordered = sorted(values)
    middle = len(ordered) // 2
    return ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2


def _ratio(value, base):
    return round(value / base, 4) if isinstance(value, (int, float)) and isinstance(base, (int, float)) and base > 0 else None


def _d7(checkpoints):
    point = (checkpoints or {}).get("d7")
    return point["views"] if point else None


def _baseline_pool(name, rows, uploads):
    """Every reel seen on the account (not only linked uploads), with its publish time and D7 views."""
    known = {upload["shortcode"]: upload for upload in uploads}
    pool = {}
    codes = dict.fromkeys(code for _, items in rows for code in items)
    codes.update(dict.fromkeys(known))
    for code in codes:
        upload = known.get(code)
        published = upload["published_at"] if upload else shortcode_published_at(code)
        if not published:
            continue
        d7 = _d7(upload["checkpoints"]) if upload else _d7(_checkpoints(rows, code, published))
        pool[code] = (datetime.fromisoformat(published), d7)
    return pool


def _index(code, published_at, d7, pool):
    if not published_at:
        return None, BASELINE_NOTE
    moment = datetime.fromisoformat(published_at)
    earlier = sorted(((at, views) for other, (at, views) in pool.items()
                      if other != code and at < moment and views is not None), reverse=True)[:BASELINE_POSTS]
    if len(earlier) < BASELINE_MINIMUM:
        return None, BASELINE_NOTE
    return _ratio(d7, _median([views for _, views in earlier])), None


def _first_transition(record, state):
    for item in record.get("history") or []:
        if isinstance(item, dict) and item.get("to") == state and isinstance(item.get("at"), str):
            return item["at"]
    return None


def _began_at(root, record, stage):
    """qa_evidence 옆 stage-gates/<stage>.begin.json 의 began_at. 그 작업실 data 밖이면 읽지 않는다."""
    evidence = record.get("qa_evidence")
    if not isinstance(evidence, str) or not evidence.strip():
        return None
    try:
        path = Path(evidence)
        if not path.is_absolute():
            path = root.parent / path
        gates = (path.parent / "stage-gates").resolve()
        if not gates.is_relative_to(root.resolve()):
            return None
        gate = gates / f"{stage}.begin.json"
        if not gate.is_file() or gate.stat().st_size > GATE_FILE_LIMIT:
            return None
        value = json.loads(gate.read_text("utf-8-sig")).get("began_at")
    except (OSError, ValueError, RuntimeError, AttributeError):
        return None
    return value if isinstance(value, str) else None


def _job_created(root):
    """(계정, 제작 편 id) -> 확인된 모바일 업로드 작업의 가장 늦은 생성 시각."""
    path = (root / "mobile-reels" / "jobs.sqlite3").resolve()
    if not path.is_file():
        return {}
    created = {}
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        for payload, in db.execute("SELECT value FROM jobs WHERE phase='submitted'"):
            state = json.loads(payload)
            if state.get("platform_acknowledged") is not True and state.get("operator_confirmed") is not True:
                continue
            package = state.get("package") or {}
            stamp = state.get("created")
            if not isinstance(stamp, (int, float)) or stamp <= 0:
                continue
            key = (package.get("account"), package.get("shortcode"))
            moment = datetime.fromtimestamp(stamp, timezone.utc)
            created[key] = max(created.get(key, moment), moment)
    return {key: moment.isoformat() for key, moment in created.items()}


def _variant_times(root, registry, upload, created):
    """영역별 귀속 시각 — 후보: 첫 시작, 대본·편집: 단계 시작(없으면 첫 시작·완료), 게시 문구: 업로드 작업 생성."""
    production = upload["production_shortcode"]
    base, _, edition = production.partition(".")
    post = registry.get(base, {})
    record = ((post.get("variants") or {}).get(edition) if edition else post.get("production")) or {}
    started = _first_transition(record, "in_progress")
    return {
        "selection": started,
        "script": _began_at(root, record, "script") or started,
        "edit": _began_at(root, record, "edit") or _first_transition(record, "completed"),
        "post_copy": created.get((upload["account"], production)) or upload["submitted_at"],
    }


def _moment(value):
    try:
        return _utc(value) if value else None
    except ExperimentLogError:
        return None


def _published_since(upload, start):
    published = _moment(upload["published_at"])
    return bool(upload["production_shortcode"] and published and published >= start)


def _judgeable_at(entry, uploads):
    """변형 시작 이후 게시된 우리 영상 중 D7 값이 5편째 모인 시각(아직이면 None)."""
    start = _utc(entry["started_at"])
    stamps = sorted(_utc(upload["checkpoints"]["d7"]["observed_at"]) for upload in uploads
                    if _published_since(upload, start) and _d7(upload["checkpoints"]) is not None)
    return stamps[JOURNAL_MINIMUM - 1] if len(stamps) >= JOURNAL_MINIMUM else None


def _overlap_windows(entries, uploads):
    """overlap_reason 이 있는 항목마다 (항목, 겹침이 끝나는 시각 또는 None=아직 안 끝남).

    겹침은 그 항목 시작 시점에 끝나지 않았던 직전 변형(영역 무관)이 판정 가능해지거나 끝날 때까지다.
    """
    windows = []
    for entry in entries:
        if not entry.get("overlap_reason"):
            continue
        start = _utc(entry["started_at"])
        earlier = [other for other in entries if other is not entry and _utc(other["started_at"]) < start
                   and (not other.get("ended_at") or _utc(other["ended_at"]) > start)]
        if not earlier:
            continue
        previous = max(earlier, key=lambda other: _utc(other["started_at"]))
        limits = [moment for moment in (_moment(previous.get("ended_at")), _judgeable_at(previous, uploads)) if moment]
        windows.append((entry, min(limits) if limits else None))
    return windows


def _attach_variants(root, registry, uploads, entries):
    """우리가 만든 업로드에 variants·overlap 을 붙이고 {업로드 번호: 영역별 귀속 시각}을 돌려준다."""
    created = _job_created(root) if entries else {}
    times = {}
    for number, upload in enumerate(uploads):
        upload["variants"], upload["overlap"] = None, False
        if not upload["production_shortcode"]:
            continue
        times[number] = _variant_times(root, registry, upload, created)
        upload["variants"] = {area: attribute(entries, area, times[number][area])
                              if _moment(times[number][area]) else None for area in AREAS}
    for entry, until in _overlap_windows(entries, uploads):
        for number, when in times.items():
            moment = _moment(when[entry["area"]])
            if uploads[number]["variants"][entry["area"]] == entry["id"] and moment and (until is None or moment < until):
                uploads[number]["overlap"] = True
    return times


def journal_verdict(values, previous_median):
    if len(values) < JOURNAL_MINIMUM or previous_median is None:
        return INSUFFICIENT
    if len(values) < JOURNAL_TRUSTED:
        return "참고만"
    wins = sum(value > previous_median for value in values)
    return "유력" if two_sided_binomial(wins, len(values)) < SIGNIFICANCE else "차이 불분명"


def _d7_values(uploads):
    return [value for value in (_d7(upload["checkpoints"]) for upload in uploads) if value is not None]


def _journal(entries, uploads, times, account_names):
    """일지 항목마다 같은 계정·같은 영역의 직전 그룹(직전 변형 또는 기준) 대비 D7 조회수 성적표."""
    ours = [(upload, times[number]) for number, upload in enumerate(uploads)
            if number in times and not upload["overlap"]]
    names = list(dict.fromkeys([*account_names, *(upload["account"] for upload, _ in ours)]))
    ordered = sorted(entries, key=lambda entry: _utc(entry["started_at"]))
    result = []
    for entry in ordered:
        area, start = entry["area"], _utc(entry["started_at"])
        earlier = [other for other in ordered if other["area"] == area and _utc(other["started_at"]) < start]
        previous = earlier[-1]["id"] if earlier else None
        accounts = {}
        for name in names:
            mine = [(upload, when) for upload, when in ours if upload["account"] == name]
            values = _d7_values([upload for upload, _ in mine if upload["variants"][area] == entry["id"]])
            group = sum(1 for upload, _ in mine if upload["variants"][area] == entry["id"])
            # 직전이 기준(기존 방식)이면 이 변형 시작 전에 만든 기준 영상만 본다.
            base = _d7_values([upload for upload, when in mine if upload["variants"][area] == previous
                               and (previous or (_moment(when[area]) or start) < start)])
            median = _median(values) if values else None
            previous_median = _median(base) if base else None
            accounts[name] = {"n_published": group, "n_d7": len(values), "median_d7": median,
                              "prev_median_d7": previous_median, "ratio": _ratio(median, previous_median),
                              "verdict": journal_verdict(values, previous_median)}
        result.append({"id": entry["id"], "area": area, "area_label": AREAS[area][1], "title": entry.get("title", ""),
                       "started_at": entry["started_at"], "ended_at": entry.get("ended_at"),
                       "previous": previous, "accounts": accounts})
    return result


def variation_guard(data_dir, area, entries, now=None):
    """experiment_log add 의 기본 검사: 끝나지 않은 직전 변형 이후 D7 값이 모인 영상이 5편 미만이면 거절 사유."""
    pending = [entry for entry in entries if not entry.get("ended_at")]
    if not pending:
        return None
    previous = max(pending, key=lambda entry: _utc(entry["started_at"]))
    try:
        uploads = build_summary(data_dir, "", now=now)["uploads"]
    except Exception:  # 성과 기록을 못 읽으면 모인 영상이 없는 것으로 본다.
        uploads = []
    start = _utc(previous["started_at"])
    ready = sum(1 for upload in uploads if _published_since(upload, start) and _d7(upload["checkpoints"]) is not None)
    if ready >= JOURNAL_MINIMUM:
        return None
    return (f"직전 변형 {previous['id']} 이후 7일 값이 모인 영상이 {ready}편뿐이에요({JOURNAL_MINIMUM}편 필요). "
            "그래도 추가하려면 --overlap-reason 에 이유를 적어 주세요.")


def build_summary(data_dir, label, now=None):
    root = Path(data_dir)
    now = now or datetime.now(timezone.utc)
    archive = read_archive_performance(Settings(data_dir=root))
    registry = load(root / "reference-status.json")["posts"]
    observations = _observations(_saved_accounts(root), read_publication_history(root))
    originals = archive["originals"]
    accounts, uploads, warnings = [], [], []
    for account in archive["accounts"]:
        name = account["username"]
        accounts.append({key: account.get(key) for key in (
            "username", "followers", "followers_observed_at", "observed_at", "refresh_failed")})
        if account["refresh_failed"]:
            warnings.append(f"@{name} 최근 성과 갱신에 실패해 마지막으로 확인한 값을 보여 줘요.")
        if not account["observed_at"]:
            warnings.append(f"@{name} 성과가 아직 한 번도 확인되지 않았어요.")
        elif now - datetime.fromisoformat(account["observed_at"]) > timedelta(hours=STALE_HOURS):
            warnings.append(f"@{name} 성과 확인이 2일 넘게 멈춰 있어요.")
        pool = _baseline_pool(name, observations.get(name, []), account["uploads"])
        for upload in account["uploads"]:
            production = upload["production_shortcode"]
            edition = (production.partition(".")[2] or None) if production else None
            reference_code = upload["reference_shortcode"]
            reference = None
            if reference_code:
                saved = registry.get(reference_code, {}).get("reference", {})
                seen = originals.get(reference_code, {})
                reference = {"username": seen.get("username") or saved.get("username"),
                             "views": seen.get("views", saved.get("views")),
                             "followers": saved.get("followers"), "rank_score": saved.get("rank_score")}
            d7 = _d7(upload["checkpoints"])
            index, note = _index(upload["shortcode"], upload["published_at"], d7, pool)
            uploads.append({
                "account": name, "edition": edition, "production_shortcode": production,
                "reference_shortcode": reference_code, "shortcode": upload["shortcode"],
                "submitted_at": upload["submitted_at"], "published_at": upload["published_at"],
                "published_at_source": upload["published_at_source"], "link_source": upload["link_source"],
                "metrics": upload["metrics"], "metrics_observed_at": upload["metrics_observed_at"],
                "in_latest": upload["in_latest"], "checkpoints": upload["checkpoints"],
                "index_d7": index, "index_note": note,
                "followers_ratio_d7": _ratio(d7, account.get("followers")),
                "reference": reference,
                "reference_ratio_d7": _ratio(d7, (reference or {}).get("views")),
            })
    if not accounts:
        warnings.append("게시 계정이 아직 등록되지 않았어요.")
    uploads.sort(key=lambda item: (item["published_at"] is None,
                                   -datetime.fromisoformat(item["published_at"]).timestamp() if item["published_at"] else 0,
                                   item["account"], item["shortcode"]))
    try:
        entries = read_entries(root)
        times = _attach_variants(root, registry, uploads, entries)
        journal = _journal(entries, uploads, times, [account["username"] for account in accounts])
    except ExperimentLogError:  # 손으로 고친 일지의 날짜가 틀려도 성과 요약 전체는 보여 준다
        warnings.append("변형 일지를 읽지 못해 변형 성적표를 비워 두었어요.")
        _attach_variants(root, registry, uploads, [])
        journal = []
    return {"workspace": {"label": label}, "generated_at": now.isoformat(timespec="seconds"),
            "accounts": accounts, "uploads": uploads, "unlinked": archive["unlinked"], "warnings": warnings,
            "journal": journal}

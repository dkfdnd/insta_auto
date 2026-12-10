"""Join the performance snapshot to confirmed uploads and reference observations."""

from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
import re
import sqlite3

from .daily_ranking import MODE, PUBLISHED_RUN_NOTE
from .post_reference import REEL_ID, instagram_reel_id
from .publication_performance import (
    COUNT, SCALE, _reel, _saved_accounts, _timestamp, read_publication_history,
    read_publication_performance, shortcode_published_at,
)
from .reference_registry import load


# 게시 주소가 안 남은 공유는 "같은 계정 + 릴스 ID 의 게시 시각 - 공유 시각" 이 이 범위일 때만 잇는다.
MATCH_EARLIEST_SECONDS = -15 * 60
MATCH_LATEST_SECONDS = 5 * 60
# 성과는 하루 한 번 읽으므로 게시 후 N시간 이상이면서 N+36시간 미만인 첫 관측을 그 시점 값으로 쓴다.
CHECKPOINT_HOURS = {"d1": 24, "d3": 72, "d7": 168}
CHECKPOINT_WINDOW_HOURS = 36
# JavaScript String.prototype.trim() 이 지우는 공백(tools/publication_performance_browser.js 제목식).
JS_WHITESPACE = ("\t\n\v\f\r \u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008"
                 "\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff")


def _iso(timestamp):
    if isinstance(timestamp, (int, float)) and timestamp > 0:
        return datetime.fromtimestamp(timestamp, timezone.utc).isoformat()
    return None


def _confirmed_uploads(root):
    path = (root / "mobile-reels" / "jobs.sqlite3").resolve()
    if not path.is_file():
        return {}
    candidates = defaultdict(dict)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        for payload, in db.execute("SELECT value FROM jobs WHERE phase='submitted'"):
            state = json.loads(payload)
            if state.get("platform_acknowledged") is not True and state.get("operator_confirmed") is not True:
                continue
            package = state.get("package", {})
            uploaded = instagram_reel_id(state.get("post_url"))
            reference = package.get("shortcode")
            name = package.get("account")
            if (not uploaded or not isinstance(reference, str) or not isinstance(name, str)
                    or not re.fullmatch(rf"{REEL_ID}(?:\.[ABC])?", reference)
                    or uploaded == reference.split(".")[0]):
                continue
            attempted = _iso(state.get("share_attempted_at"))
            previous = candidates[name, uploaded].get(reference)
            candidates[name, uploaded][reference] = max(
                filter(None, (attempted, previous)), default=None
            )
    return {key: next(iter(matches.items())) for key, matches in candidates.items() if len(matches) == 1}


def _reference_observations(settings, wanted):
    root = settings.data_dir.resolve()
    reports = [settings.report_path]
    if settings.db_path.is_file():
        with closing(sqlite3.connect(settings.db_path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            reports.extend(Path(note[len(PUBLISHED_RUN_NOTE):]) for note, in db.execute(
                "SELECT notes FROM runs WHERE notes LIKE ? ORDER BY started_at DESC, id DESC",
                (PUBLISHED_RUN_NOTE + "%",),
            ))
    observed = {}
    for path in dict.fromkeys(reports):
        resolved = path.resolve()
        if not resolved.is_relative_to(root):
            continue
        try:
            report = json.loads(resolved.read_text("utf-8"))
        except (OSError, ValueError):
            continue
        if report.get("ranking_mode") != MODE or report.get("is_sample"):
            continue
        for row in report.get("posts", []):
            code = row.get("shortcode")
            if code not in wanted:
                continue
            stamp = _iso(row.get("evaluated_at") or report.get("generated_at"))
            previous = observed.get(code, {})
            if previous and (previous.get("observed_at") or "") >= (stamp or ""):
                continue
            observed[code] = {key: row[key] for key in (
                "username", "views", "views_display", "likes", "comments",
            ) if key in row}
            observed[code]["observed_at"] = stamp
    return observed


def _apply_reference_engagement(root, registry, observed):
    try:
        saved = json.loads((root / "reference-performance.json").read_text("utf-8"))
    except (OSError, ValueError):
        return
    if not isinstance(saved, dict):
        return
    for code, metrics in observed.items():
        row = saved.get(code)
        owner = registry.get(code, {}).get("reference", {}).get("username")
        if not isinstance(row, dict) or not owner or owner != row.get("username"):
            continue
        stamp = _timestamp(row.get("observed_at"))
        record = _reel({**row, "shortcode": code})
        if not stamp or not record:
            continue
        for name in ("likes", "comments"):
            if record[name] is not None:
                metrics[name] = record[name]
                metrics["engagement_observed_at"] = stamp
                if name + "_label" in record:
                    metrics[name + "_label"] = record[name + "_label"]


def caption_title(caption):
    """Tile title the browser reads for a reel: the caption's first sentence, 65 UTF-16 units."""
    first = re.split(r"\n|\. |\? |! ", caption if isinstance(caption, str) else "")[0].strip(JS_WHITESPACE)
    return first.encode("utf-16-le", "surrogatepass")[:130].decode("utf-16-le", "surrogatepass")


def _count(label):
    match = COUNT.fullmatch(label.strip().replace(",", "")) if isinstance(label, str) else None
    if not match:
        return None
    digits, unit = match.groups()
    return int(Decimal(digits) * SCALE[unit.upper()])


def _moment(value):
    return datetime.fromisoformat(value)


def _observations(saved_accounts, history):
    """Per account, each observation (history lines and the latest snapshot), oldest first."""
    found = defaultdict(dict)
    for line in history:
        found[line["account"]].setdefault(_timestamp(line["observed_at"]), line["posts"])
    for name, account in saved_accounts.items():
        observed = _timestamp(account.get("observed_at")) if isinstance(account, dict) else None
        if observed and isinstance(account.get("posts"), list):
            found[name].setdefault(observed, account["posts"])
    result = {}
    for name, lines in found.items():
        rows = []
        for observed, posts in lines.items():
            items = {}
            for row in posts:
                item = _reel(row)
                if item:
                    items.setdefault(item["shortcode"], item)
            rows.append((observed, items))
        result[name] = sorted(rows, key=lambda row: _moment(row[0]))
    return result


def _checkpoints(observations, code, published_at):
    """First observation at least 1/3/7 days after publishing (and under 36 hours later), else None."""
    points = dict.fromkeys(CHECKPOINT_HOURS)
    if not published_at:
        return points
    start = _moment(published_at)
    for key, hours in CHECKPOINT_HOURS.items():
        for observed, items in observations:
            item = items.get(code)
            elapsed = (_moment(observed) - start).total_seconds() / 3600
            if item and item["views"] is not None and hours <= elapsed < hours + CHECKPOINT_WINDOW_HOURS:
                points[key] = {"views": item["views"], "likes": item["likes"], "comments": item["comments"],
                               "observed_at": observed, "hours": round(elapsed, 1)}
                break
    return points


def _last_observed(observations, code):
    for observed, items in reversed(observations):
        if code in items:
            item = dict(items[code])
            if item["published_at"]:
                item["published_at_source"] = "observed"
            else:
                decoded = shortcode_published_at(code)
                if decoded:
                    item["published_at"] = decoded
                    item["published_at_source"] = "shortcode"
            return observed, item
    return None, None


def _titles(observations):
    titles = defaultdict(dict)
    for name, rows in observations.items():
        for _, items in rows:
            for code, item in items.items():
                if item["title"] or code not in titles[name]:
                    titles[name][code] = item["title"]
    return titles


def _shares_without_url(root):
    """Confirmed shares that never recorded a post URL, and every reel id a post URL already claims."""
    path = (root / "mobile-reels" / "jobs.sqlite3").resolve()
    if not path.is_file():
        return [], set()
    pending, claimed = [], set()
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        for payload, in db.execute("SELECT value FROM jobs WHERE phase='submitted'"):
            state = json.loads(payload)
            if state.get("platform_acknowledged") is not True and state.get("operator_confirmed") is not True:
                continue
            package = state.get("package", {})
            reference = package.get("shortcode")
            name = package.get("account")
            if not isinstance(name, str) or not isinstance(reference, str):
                continue
            uploaded = instagram_reel_id(state.get("post_url"))
            if uploaded:
                claimed.add((name, uploaded))
            elif not state.get("post_url") and re.fullmatch(rf"{REEL_ID}(?:\.[ABC])?", reference):
                attempted = state.get("share_attempted_at")
                pending.append({"account": name, "production": reference, "caption": package.get("caption"),
                                "attempted": attempted if isinstance(attempted, (int, float)) and attempted > 0 else None})
    return pending, claimed


def _match_shares(pending, linked, claimed, observations):
    """Link a share to the one reel published in its time window, only when both sides are unique."""
    taken = claimed | set(linked)
    productions = {(name, production) for (name, _), (production, _) in linked.items()}
    titles = _titles(observations)
    windows, unlinked, matched = [], [], {}
    for job in pending:
        name, production = job["account"], job["production"]
        if (name, production) in productions:
            continue
        entry = {"account": name, "production_shortcode": production,
                 "share_attempted_at": _iso(job["attempted"])}
        if job["attempted"] is None:
            unlinked.append({**entry, "reason": "no_share_time"})
            continue
        codes = []
        for code in titles.get(name, {}):
            published = shortcode_published_at(code)
            if ((name, code) in taken or code == production.split(".")[0] or not published):
                continue
            if MATCH_EARLIEST_SECONDS <= _moment(published).timestamp() - job["attempted"] <= MATCH_LATEST_SECONDS:
                codes.append(code)
        windows.append((job, entry, codes))
    claims = Counter((job["account"], code) for job, _, codes in windows for code in codes)
    for job, entry, codes in windows:
        name = job["account"]
        if not codes:
            unlinked.append({**entry, "reason": "no_candidate"})
        elif len(codes) > 1 or claims[name, codes[0]] > 1:
            unlinked.append({**entry, "reason": "ambiguous"})
        elif titles[name][codes[0]] and titles[name][codes[0]] != caption_title(job["caption"]):
            unlinked.append({**entry, "reason": "title_mismatch"})
        else:
            matched[name, codes[0]] = (job["production"], entry["share_attempted_at"])
    return matched, unlinked


def _followers(saved_account, history, name):
    raw = saved_account if isinstance(saved_account, dict) else {}
    label, observed = raw.get("followers_label"), _timestamp(raw.get("followers_observed_at"))
    if _count(label) is None or not observed:
        label, observed = None, None
        for line in history:
            if line["account"] == name and _count(line.get("followers_label")) is not None:
                label, observed = line["followers_label"], _timestamp(line["observed_at"])
    return _count(label), observed


def read_archive_performance(settings):
    root = settings.data_dir
    registry = load(root / "reference-status.json")["posts"]
    saved = read_publication_performance(root)
    jobs = _confirmed_uploads(root)
    saved_accounts = _saved_accounts(root)
    history = read_publication_history(root)
    observations = _observations(saved_accounts, history)
    pending, claimed = _shares_without_url(root)
    matched, unlinked = _match_shares(pending, jobs, claimed, observations)
    links = {**dict.fromkeys(jobs, "post_url"), **dict.fromkeys(matched, "matched")}
    jobs = {**jobs, **matched}
    wanted = {code for code, entry in registry.items() if entry.get("production", {}).get("state") == "completed"}
    wanted.update(production.split(".")[0] for production, _ in jobs.values())
    observed = _reference_observations(settings, wanted)
    for code in wanted:
        entry = registry.get(code, {})
        reference = entry.get("reference", {})
        if code not in observed and reference.get("views") is not None:
            observed[code] = {key: reference[key] for key in (
                "username", "views", "views_display",
            ) if key in reference}
            observed[code]["observed_at"] = _iso(reference.get("report_generated_at"))
    _apply_reference_engagement(root, registry, observed)
    for account in saved["accounts"]:
        name = account["username"]
        own_posts = {post["shortcode"]: post for post in account["posts"]}
        published = {code: match for (user, code), match in jobs.items() if user == name}
        account_observations = observations.get(name, [])
        account["followers"], account["followers_observed_at"] = _followers(saved_accounts.get(name), history, name)
        entries = []
        for code in dict.fromkeys([*own_posts, *published]):
            production, submitted = published.get(code, (None, None))
            reference_code, _, variant = (production or "").partition(".")
            record = registry.get(reference_code, {})
            state = (record.get("variants", {}).get(variant, {}) if variant
                     else record.get("production", {}))
            metrics, metrics_observed_at = own_posts.get(code), account["observed_at"]
            if metrics is None:  # 최신 12편 밖으로 밀린 업로드는 이력의 마지막 관측값을 쓴다.
                metrics_observed_at, metrics = _last_observed(account_observations, code)
            published_at, source = submitted, "share"
            if not published_at:
                published_at, source = shortcode_published_at(code), "shortcode"
            if not published_at and metrics and metrics.get("published_at"):
                published_at, source = metrics["published_at"], "observed"
            entries.append({
                "shortcode": code,
                "production_shortcode": production,
                "can_open": state.get("state") == "completed",
                "reference_shortcode": reference_code or None,
                "submitted_at": submitted,
                "metrics": metrics,
                "published_at": published_at,
                "published_at_source": source if published_at else None,
                "link_source": links.get((name, code)),
                "checkpoints": _checkpoints(account_observations, code, published_at),
                "metrics_observed_at": metrics_observed_at if metrics else None,
                "in_latest": code in own_posts,
            })
        account["uploads"] = entries
    return {**saved, "originals": observed, "unlinked": unlinked}

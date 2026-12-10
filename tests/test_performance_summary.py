from datetime import timedelta
import json

import pytest

from hotpost.performance_summary import build_summary, journal_verdict, variation_guard
from tests.performance_fixtures import (
    at, code_at, iso, job, post, reference, snapshot, write_history, write_installation, write_jobs,
    write_latest, write_registry,
)

REF = "REFaaaaaaa1"
CAPTION_TITLE = "다이소 북커버 써 봤어요"


def account_with_seven_reels(root, views=(100, 200, 300, 400, 500, 600, 700)):
    """Seven reels a day apart; every day at +2h the account is observed (so D7 = 170 hours)."""
    codes = [code_at(at(days=day), day) for day in range(len(views))]
    lines = []
    for day in range(1, len(views) + 9):
        moment = at(2, day)
        rows = [post(code, views[number]) for number, code in enumerate(codes) if at(days=number) < moment]
        lines.append(("one", moment, rows, "2,000"))
    write_history(root, lines)
    write_latest(root, {"one": (lines[-1][1], lines[-1][2], {})})
    return codes, lines[-1][1]


def test_index_d7_uses_the_median_of_up_to_ten_earlier_reels(tmp_path):
    root = tmp_path / "data"
    write_installation(root, ["one"])
    codes, last = account_with_seven_reels(root)
    summary = build_summary(root, "기존 작업실", now=last + timedelta(hours=1))
    by_code = {upload["shortcode"]: upload for upload in summary["uploads"]}
    assert [by_code[code]["checkpoints"]["d7"]["views"] for code in codes] == [100, 200, 300, 400, 500, 600, 700]
    assert by_code[codes[6]]["index_d7"] == 2.0  # 700 / median(100..600)=350
    assert by_code[codes[5]]["index_d7"] == 2.0 and by_code[codes[5]]["index_note"] is None  # 600 / 300
    assert by_code[codes[4]]["index_d7"] is None and by_code[codes[4]]["index_note"] == "기준선 형성 중"
    assert by_code[codes[6]]["followers_ratio_d7"] == 0.35
    assert summary["accounts"] == [{"username": "one", "followers": 2000, "followers_observed_at": iso(last),
                                    "observed_at": iso(last), "refresh_failed": False}]
    assert [upload["shortcode"] for upload in summary["uploads"]] == codes[::-1]
    assert summary["workspace"] == {"label": "기존 작업실"} and summary["warnings"] == []


def test_baseline_counts_reels_seen_only_in_history(tmp_path):
    root = tmp_path / "data"
    write_installation(root, ["one"])
    codes, last = account_with_seven_reels(root)
    write_latest(root, {"one": (last, [post(codes[6], 700)], {})})  # 앞의 6편은 최신 12편 밖(이력에만 있음)
    summary = build_summary(root, "작업실", now=last + timedelta(hours=1))
    assert [upload["shortcode"] for upload in summary["uploads"]] == [codes[6]]
    assert summary["uploads"][0]["index_d7"] == 2.0


def populated(root):
    write_installation(root, ["one", "two"])
    write_registry(root, {REF: reference(views=50_000, followers=8_000, rank_score=7.25, variants="ABC")})
    shared = at(0)
    reel = code_at(shared + timedelta(seconds=150))
    write_jobs(root, [job("one", REF + ".A", shared), job("two", REF + ".B", at(1))])
    write_history(root, [("one", at(170), [post(reel, 5000, CAPTION_TITLE, 40, 3)], "1만")])
    write_latest(root, {"one": (at(170), [post(reel, 5000, CAPTION_TITLE, 40, 3)], {})})
    return reel


def test_summary_links_reference_and_lists_unlinked(tmp_path):
    root = tmp_path / "data"
    reel = populated(root)
    summary = build_summary(root, "두 번째 작업실", now=at(171))
    upload = summary["uploads"][0]
    assert upload["shortcode"] == reel and upload["edition"] == "A" and upload["link_source"] == "matched"
    assert upload["reference"] == {"username": "creator", "views": 50_000, "followers": 8_000, "rank_score": 7.25}
    assert upload["reference_ratio_d7"] == 0.1 and upload["followers_ratio_d7"] == 0.5
    assert summary["unlinked"] == [{"account": "two", "production_shortcode": REF + ".B",
                                    "share_attempted_at": iso(at(1)), "reason": "no_candidate"}]
    assert any("@two" in warning for warning in summary["warnings"])


def test_build_summary_never_writes_and_never_exposes_paths(tmp_path):
    root = tmp_path / "data"
    populated(root)
    (root / "report.json").write_text("{}", "utf-8")
    before = snapshot(root)
    summary = build_summary(root, "작업실", now=at(171))
    assert snapshot(root) == before
    text = json.dumps(summary, ensure_ascii=False)
    for form in (str(tmp_path), tmp_path.as_posix(), json.dumps(str(tmp_path))[1:-1], tmp_path.name):
        assert form not in text


def test_missing_data_folder_gives_an_empty_summary_without_creating_it(tmp_path):
    root = tmp_path / "nothing"
    summary = build_summary(root, "빈 작업실", now=at(0))
    assert summary["accounts"] == summary["uploads"] == summary["unlinked"] == []
    assert summary["warnings"] == ["게시 계정이 아직 등록되지 않았어요."]
    assert summary["journal"] == []
    assert not root.exists()


# ── 변형 일지 귀속·성적표·겹침·"한 번에 하나" 검사 ──────────────────────────────

def write_log(root, entries):
    root.mkdir(parents=True, exist_ok=True)
    full = [{"note": "", "ended_at": None, "files": [], "overlap_reason": None, "title": entry["id"] + " 변형", **entry}
            for entry in entries]
    (root / "experiment-log.json").write_text(json.dumps({"schema": 1, "entries": full}, ensure_ascii=False), "utf-8")


def produced(root, views, gates=None, created=None):
    """Reels made by us, one a day (reference REF{day}, 1안). Selection starts 3h and finishes 1h before posting.

    gates: {day: (folder holding final-qa.json, script began_at)}; created: {day: job creation datetime}.
    """
    gates, created = gates or {}, created or {}
    codes = [code_at(at(days=day), day) for day in range(len(views))]
    posts, jobs = {}, []
    for day, code in enumerate(codes):
        ref = f"REF{day:08d}"
        record = {"state": "completed", "history": [
            {"from": "not_started", "to": "in_progress", "at": iso(at(-3, day))},
            {"from": "in_progress", "to": "completed", "at": iso(at(-1, day))}]}
        if day in gates:
            folder, began = gates[day]
            (folder / "stage-gates").mkdir(parents=True, exist_ok=True)
            (folder / "stage-gates" / "script.begin.json").write_text(json.dumps({"began_at": iso(began)}), "utf-8")
            record["qa_evidence"] = str(folder / "final-qa.json")
        posts[ref] = {**reference(), "variants": {"A": record}}
        phase, state = job("one", ref + ".A", at(days=day), post_url=f"https://www.instagram.com/reel/{code}/")
        if day in created:
            state["created"] = created[day].timestamp()
        jobs.append((phase, state))
    write_installation(root, ["one"])
    write_registry(root, posts)
    write_jobs(root, jobs)
    lines = []
    for day in range(1, len(views) + 9):
        moment = at(2, day)
        lines.append(("one", moment, [post(code, views[number]) for number, code in enumerate(codes)
                                      if at(days=number) < moment], None))
    write_history(root, lines)
    write_latest(root, {"one": (lines[-1][1], lines[-1][2], {})})
    return codes


def by_day(summary, codes):
    found = {upload["shortcode"]: upload for upload in summary["uploads"]}
    return [found[code] for code in codes]


def test_uploads_are_attributed_by_stage_times_and_the_journal_compares_with_the_baseline(tmp_path):
    root = tmp_path / "data"
    inside, outside = root / "prod" / "day5", tmp_path / "outside" / "day4"
    codes = produced(root, [100] * 5 + [300] * 7,
                     gates={5: (inside, at(1, 6)), 4: (outside, at(1, 6))},  # 4일차는 data 밖이라 읽지 않는다
                     created={11: at(-3, 10)})
    write_log(root, [{"id": "W1", "area": "script", "started_at": iso(at(-10, 6))},
                     {"id": "P1", "area": "post_copy", "started_at": iso(at(-2, 10))}])
    summary = build_summary(root, "작업실", now=at(0, 30))
    uploads = by_day(summary, codes)
    assert [upload["variants"]["script"] for upload in uploads] == [None] * 5 + ["W1"] * 7
    assert [upload["variants"]["post_copy"] for upload in uploads][9:] == [None, "P1", None]  # 11일차는 작업 생성 시각
    assert all(upload["variants"]["selection"] is None and upload["variants"]["edit"] is None for upload in uploads)
    assert not any(upload["overlap"] for upload in uploads)
    w1, p1 = summary["journal"]
    assert (w1["id"], w1["area"], w1["area_label"], w1["title"], w1["previous"]) == ("W1", "script", "대본", "W1 변형", None)
    assert w1["accounts"] == {"one": {"n_published": 7, "n_d7": 7, "median_d7": 300, "prev_median_d7": 100,
                                      "ratio": 3.0, "verdict": "참고만"}}
    assert p1["accounts"]["one"]["n_published"] == 1 and p1["accounts"]["one"]["verdict"] == "표본 부족 — 판단 금지"
    assert str(tmp_path) not in json.dumps(summary, ensure_ascii=False)


@pytest.mark.parametrize("after,expected", [([300] * 10, "유력"), ([300] * 5 + [50] * 5, "차이 불분명")])
def test_ten_or_more_d7_values_use_the_binomial_test(tmp_path, after, expected):
    root = tmp_path / "data"
    produced(root, [100] * 5 + after)
    write_log(root, [{"id": "W1", "area": "script", "started_at": iso(at(-10, 5))},
                     {"id": "W2", "area": "script", "started_at": iso(at(0, 40))}])
    w1, w2 = build_summary(root, "작업실", now=at(0, 40))["journal"]
    assert w1["accounts"]["one"]["n_d7"] == 10 and w1["accounts"]["one"]["verdict"] == expected
    assert w2["previous"] == "W1" and w2["accounts"]["one"]["prev_median_d7"] == w1["accounts"]["one"]["median_d7"]
    assert w2["accounts"]["one"]["n_published"] == 0


def test_overlapping_variants_mark_videos_and_leave_them_out_of_the_journal(tmp_path):
    root = tmp_path / "data"
    codes = produced(root, [100] * 6 + [300] * 6)
    write_log(root, [{"id": "W1", "area": "script", "started_at": iso(at(-10, 6))},
                     {"id": "E1", "area": "edit", "started_at": iso(at(-10, 8)), "overlap_reason": "사용자 요청"}])
    summary = build_summary(root, "작업실", now=at(0, 30))
    uploads = by_day(summary, codes)
    assert [upload["overlap"] for upload in uploads] == [False] * 8 + [True] * 4
    assert [upload["variants"]["edit"] for upload in uploads] == [None] * 8 + ["E1"] * 4
    w1, e1 = summary["journal"]
    assert w1["accounts"]["one"]["n_published"] == 2 and w1["accounts"]["one"]["verdict"] == "표본 부족 — 판단 금지"
    assert e1["accounts"]["one"]["n_published"] == 0


def test_overlap_ends_when_the_previous_variant_becomes_judgeable(tmp_path):
    root = tmp_path / "data"
    codes = produced(root, [100] * 20)
    write_log(root, [{"id": "W1", "area": "script", "started_at": iso(at(-10, 2))},
                     {"id": "E1", "area": "edit", "started_at": iso(at(-10, 8)), "overlap_reason": "급함"}])
    uploads = by_day(build_summary(root, "작업실", now=at(0, 40)), codes)
    # W1 이후 다섯 번째 영상(6일차)의 7일 값은 13일차 관측에서 모인다: 그 뒤에 편집한 영상은 겹침이 아니다.
    assert [day for day, upload in enumerate(uploads) if upload["overlap"]] == [8, 9, 10, 11, 12, 13]


def test_reels_not_made_by_us_have_no_variants_and_a_broken_log_is_a_warning(tmp_path):
    root = tmp_path / "data"
    write_installation(root, ["one"])
    account_with_seven_reels(root)
    (root / "experiment-log.json").write_text("{ broken", "utf-8")
    summary = build_summary(root, "작업실", now=at(0, 30))
    assert {(upload["variants"], upload["overlap"]) for upload in summary["uploads"]} == {(None, False)}
    assert summary["journal"] == [] and "변형 일지를 읽지 못해" in " ".join(summary["warnings"])


def test_journal_verdict_thresholds():
    assert journal_verdict([1, 2, 3, 4], 1) == "표본 부족 — 판단 금지"
    assert journal_verdict([5] * 9, None) == "표본 부족 — 판단 금지"
    assert journal_verdict([5] * 9, 1) == "참고만"
    assert journal_verdict([5] * 10, 1) == "유력" and journal_verdict([0] * 10, 1) == "유력"
    assert journal_verdict([5] * 8 + [0] * 2, 1) == "차이 불분명"


def test_variation_guard_allows_the_first_and_counts_d7_videos_after_the_open_one(tmp_path):
    empty = tmp_path / "nothing"
    assert variation_guard(empty, "script", []) is None
    assert variation_guard(empty, "script", [{"id": "W1", "area": "script", "started_at": iso(at(0)),
                                              "ended_at": None}]) == (
        "직전 변형 W1 이후 7일 값이 모인 영상이 0편뿐이에요(5편 필요). "
        "그래도 추가하려면 --overlap-reason 에 이유를 적어 주세요.")
    assert not empty.exists()
    root = tmp_path / "data"
    produced(root, [100] * 12)
    open_entry = {"id": "E1", "area": "edit", "started_at": iso(at(-10, 6)), "ended_at": None}
    assert variation_guard(root, "script", [open_entry], now=at(0, 30)) is None  # 6~11일차 6편
    later = {**open_entry, "started_at": iso(at(-10, 9))}
    assert "E1 이후 7일 값이 모인 영상이 3편뿐" in variation_guard(root, "script", [later], now=at(0, 30))
    assert variation_guard(root, "script", [{**later, "ended_at": iso(at(0, 10))}], now=at(0, 30)) is None

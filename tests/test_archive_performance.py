from datetime import timedelta
import importlib.util
from pathlib import Path

import pytest

from hotpost.archive_performance import caption_title, read_archive_performance
from hotpost.config import Settings
from hotpost.publication_performance import shortcode_published_at
from tests.performance_fixtures import (
    at, code_at, iso, job, post, reference, write_history, write_installation, write_jobs, write_latest,
    write_registry,
)

ROOT = Path(__file__).resolve().parents[1]
ORIGINAL = ROOT / "local" / "shared-pc-backup-20261128" / "hotpost" / "archive_performance.py"
REF = "REFaaaaaaa1"
REF2 = "REFbbbbbbb2"
CAPTION = "다이소 북커버 써 봤어요. 정말 편해요"


def settings(tmp_path):
    return Settings(data_dir=tmp_path / "data", influencer_file=tmp_path / "accounts.txt", web_dir=tmp_path / "web")


def uploads(result, name="one"):
    return {upload["shortcode"]: upload for account in result["accounts"]
            if account["username"] == name for upload in account["uploads"]}


@pytest.fixture
def data(tmp_path):
    root = tmp_path / "data"
    write_installation(root, ["one"])
    write_registry(root, {REF: reference(variants="ABC"), REF2: reference(variants="ABC")})
    return root


def test_synthetic_reel_ids_decode_to_their_time():
    assert shortcode_published_at(code_at(at(1))) == at(1).isoformat(timespec="seconds")


def test_caption_title_matches_the_browser_tile_rule():
    assert caption_title(CAPTION) == "다이소 북커버 써 봤어요"
    assert caption_title("  첫 줄\n둘째 줄") == "첫 줄"
    assert caption_title("궁금하죠? 답은") == "궁금하죠"
    assert caption_title("가" * 70) == "가" * 65
    assert caption_title(None) == ""


def test_share_without_post_url_links_to_the_one_reel_in_its_window(tmp_path, data):
    shared = at(0)
    reel = code_at(shared + timedelta(seconds=160))
    write_jobs(data, [job("one", REF + ".A", shared)])
    write_latest(data, {"one": (at(30), [post(reel, 1200, "다이소 북커버 써 봤어요", 30, 4)], {})})
    result = read_archive_performance(settings(tmp_path))
    upload = uploads(result)[reel]
    assert upload["production_shortcode"] == REF + ".A" and upload["link_source"] == "matched"
    assert upload["submitted_at"] == upload["published_at"] == iso(shared)
    assert upload["published_at_source"] == "share" and upload["in_latest"] is True
    assert upload["metrics"]["views"] == 1200 and upload["metrics_observed_at"] == iso(at(30))
    assert upload["checkpoints"]["d1"] == {"views": 1200, "likes": 30, "comments": 4,
                                          "observed_at": iso(at(30)), "hours": 30.0}
    assert result["unlinked"] == []
    assert REF in result["originals"]


def test_window_edges_and_empty_title_still_link(tmp_path, data):
    early, late = at(0), at(5)
    write_jobs(data, [job("one", REF + ".A", early), job("one", REF2 + ".A", late)])
    write_latest(data, {"one": (at(30), [
        post(code_at(early - timedelta(minutes=15)), 10),          # 정확히 -15분: 연결
        post(code_at(late + timedelta(minutes=5, seconds=1)), 20),  # +5분 1초: 범위 밖
    ], {})})
    result = read_archive_performance(settings(tmp_path))
    linked = {u["production_shortcode"]: u["link_source"] for u in uploads(result).values()}
    assert linked == {REF + ".A": "matched", None: None}
    assert [(item["production_shortcode"], item["reason"]) for item in result["unlinked"]] == [(REF2 + ".A", "no_candidate")]


def test_ambiguous_windows_are_rejected_on_both_sides(tmp_path, data):
    shared = at(0)
    first, second = code_at(shared + timedelta(seconds=60)), code_at(shared + timedelta(seconds=120), 1)
    write_jobs(data, [job("one", REF + ".A", shared)])
    write_latest(data, {"one": (at(30), [post(first, 10), post(second, 20)], {})})
    result = read_archive_performance(settings(tmp_path))
    assert all(u["link_source"] is None for u in uploads(result).values())
    assert result["unlinked"][0]["reason"] == "ambiguous"

    other = tmp_path / "other"
    write_installation(other / "data", ["one"])
    write_registry(other / "data", {REF: reference(variants="ABC"), REF2: reference(variants="ABC")})
    write_jobs(other / "data", [job("one", REF + ".A", shared), job("one", REF2 + ".B", shared + timedelta(seconds=30))])
    write_latest(other / "data", {"one": (at(30), [post(first, 10)], {})})
    result = read_archive_performance(settings(other))
    assert uploads(result)[first]["link_source"] is None
    assert sorted(item["reason"] for item in result["unlinked"]) == ["ambiguous", "ambiguous"]


def test_title_mismatch_is_rejected(tmp_path, data):
    shared = at(0)
    reel = code_at(shared + timedelta(seconds=100))
    write_jobs(data, [job("one", REF + ".A", shared)])
    write_latest(data, {"one": (at(30), [post(reel, 10, "전혀 다른 영상 제목")], {})})
    result = read_archive_performance(settings(tmp_path))
    assert uploads(result)[reel]["production_shortcode"] is None
    assert result["unlinked"] == [{"account": "one", "production_shortcode": REF + ".A",
                                   "share_attempted_at": iso(shared), "reason": "title_mismatch"}]


def test_post_url_wins_and_its_reel_is_not_a_candidate(tmp_path, data):
    shared = at(0)
    reel = code_at(shared + timedelta(seconds=90))
    write_jobs(data, [
        job("one", REF + ".A", shared, post_url=f"https://www.instagram.com/reel/{reel}/", flag="operator_confirmed"),
        job("one", REF2 + ".A", shared + timedelta(seconds=30)),
        job("one", REF2 + ".B"),  # 공유 시각 없음
    ])
    write_latest(data, {"one": (at(30), [post(reel, 10, "다이소 북커버 써 봤어요")], {})})
    result = read_archive_performance(settings(tmp_path))
    upload = uploads(result)[reel]
    assert (upload["production_shortcode"], upload["link_source"]) == (REF + ".A", "post_url")
    assert sorted((item["production_shortcode"], item["reason"]) for item in result["unlinked"]) == [
        (REF2 + ".A", "no_candidate"), (REF2 + ".B", "no_share_time")]


def test_checkpoint_window_boundaries(tmp_path, data):
    shared = at(0)
    reel = code_at(shared + timedelta(seconds=100))
    write_jobs(data, [job("one", REF + ".A", shared)])
    write_history(data, [("one", at(hours), [post(reel, int(hours * 10))], None)
                         for hours in (23.9, 24.0, 108.0, 170.0)])
    write_latest(data, {"one": (at(170), [post(reel, 1700)], {})})
    points = uploads(read_archive_performance(settings(tmp_path)))[reel]["checkpoints"]
    assert points["d1"]["observed_at"] == iso(at(24)) and points["d1"]["hours"] == 24.0 and points["d1"]["views"] == 240
    assert points["d3"] is None  # 72+36시간 정각은 범위 밖, 0 으로 채우지 않는다
    assert points["d7"]["views"] == 1700 and points["d7"]["hours"] == 170.0

    write_history(data, [("one", at(hours), [post(reel, 5)], None) for hours in (71.9, 107.9)])
    write_latest(data, {"one": (at(107.9), [post(reel, 5)], {})})
    points = uploads(read_archive_performance(settings(tmp_path)))[reel]["checkpoints"]
    assert points["d1"] is None and points["d3"]["hours"] == 107.9 and points["d7"] is None


def test_upload_pushed_out_of_latest_uses_its_last_history_observation(tmp_path, data):
    shared = at(0)
    reel = code_at(shared + timedelta(seconds=100))
    newer = [post(code_at(at(days=2, hours=n), n), 1) for n in range(12)]
    write_jobs(data, [job("one", REF + ".A", shared)])
    write_history(data, [("one", at(26), [post(reel, 500, "다이소 북커버 써 봤어요", 7)], "1.2만"),
                         ("one", at(50), [post(reel, 900, "다이소 북커버 써 봤어요", 9)], None)])
    write_latest(data, {"one": (at(days=4), newer, {})})
    result = read_archive_performance(settings(tmp_path))
    upload = uploads(result)[reel]
    assert upload["in_latest"] is False and upload["link_source"] == "matched"
    assert upload["metrics"]["views"] == 900 and upload["metrics"]["likes"] == 9
    assert upload["metrics_observed_at"] == iso(at(50))
    account = result["accounts"][0]
    assert account["followers"] == 12000 and account["followers_observed_at"] == iso(at(26))


def test_latest_followers_label_wins(tmp_path, data):
    write_latest(data, {"one": (at(30), [post(code_at(at(1)), 10)],
                                {"followers_label": "3,456", "followers_observed_at": iso(at(30))})})
    account = read_archive_performance(settings(tmp_path))["accounts"][0]
    assert (account["followers"], account["followers_observed_at"]) == (3456, iso(at(30)))


def _load_original():
    if not ORIGINAL.is_file():
        pytest.skip("오늘 작업 전 원본 백업이 이 PC에만 있어요.")
    spec = importlib.util.spec_from_file_location("hotpost._archive_performance_original", ORIGINAL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


NEW_ACCOUNT_KEYS = {"followers", "followers_observed_at"}
NEW_UPLOAD_KEYS = {"published_at", "published_at_source", "link_source", "checkpoints", "metrics_observed_at", "in_latest"}


def test_existing_keys_match_the_original_module_without_history(tmp_path, data):
    original = _load_original()
    linked, unlinked_old = code_at(at(0, 1)), code_at(at(0, 2))
    write_registry(data, {REF: reference(variants="ABC"), REF2: reference()})
    write_jobs(data, [
        job("one", REF + ".B", at(0, 1), post_url=f"https://www.instagram.com/reel/{linked}/"),
        job("one", REF2, at(0, 2), post_url=f"https://www.instagram.com/reel/{unlinked_old}/", flag="operator_confirmed"),
        job("one", REF + ".C", at(0, 3), post_url=f"https://www.instagram.com/reel/{REF}/"),  # 원본 ID 는 제외
    ])
    write_latest(data, {"one": (at(0, 5), [post(linked, 3400, "북커버", 12, 1), post(code_at(at(0, 4)), "1.5만")],
                                {"followers_label": "900", "followers_observed_at": iso(at(0, 5))})})
    (data / "reference-performance.json").write_text(
        '{"%s": {"username": "creator", "observed_at": "%s", "likes_label": "1,234", "comments_label": "56"}}'
        % (REF, iso(at(0, 5))), "utf-8")
    before = original.read_archive_performance(settings(tmp_path))
    after = read_archive_performance(settings(tmp_path))
    assert set(after) - set(before) == {"unlinked"} and after["unlinked"] == []
    for account in after["accounts"]:
        assert NEW_ACCOUNT_KEYS <= set(account)
        for upload in account["uploads"]:
            assert NEW_UPLOAD_KEYS <= set(upload) and upload["link_source"] in ("post_url", None)
            for key in NEW_UPLOAD_KEYS:
                del upload[key]
        for key in NEW_ACCOUNT_KEYS:
            del account[key]
    del after["unlinked"]
    assert after == before
    assert len(before["accounts"][0]["uploads"]) == 3

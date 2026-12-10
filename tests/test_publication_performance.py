from datetime import datetime, timedelta, timezone
import json

import pytest

from hotpost import publication_performance as performance
from hotpost.publication_performance import (
    FILENAME, HISTORY_FILENAME, apply_publication_observations, read_publication_history,
    read_publication_performance, shortcode_published_at,
)

CODE_A = "DLjKXxXgeJA"  # synthetic: 2025-07-01T03:04:05Z
CODE_B = "Df-n9Xz____"  # synthetic: 2026-11-20T21:30:00Z


def outcome(attempted, accounts):
    return {"attempted_at": attempted, "stop_reason": None, "accounts": accounts}


def observed(at, posts, **extra):
    return {"observed_at": at, "posts": posts, **extra}


POSTS = [
    {"shortcode": CODE_A, "title": "다이소 북커버", "views_label": "1.2만", "likes_label": "30", "comments_label": "4"},
    {"shortcode": CODE_B, "title": "", "views_label": "880"},
]


def history(root):
    text = (root / HISTORY_FILENAME).read_text("utf-8")
    return [json.loads(line) for line in text.split("\n") if line]


def test_updated_account_appends_one_history_line_and_keeps_latest_format(tmp_path):
    summary = apply_publication_observations(tmp_path, ["one"], outcome(
        "2026-11-28T07:00:00+00:00",
        {"one": observed("2026-11-28T07:01:00+00:00", POSTS, followers_label=" 1,234 ")}))
    assert summary["accounts"]["one"]["status"] == "updated"
    latest = json.loads((tmp_path / FILENAME).read_text("utf-8"))["accounts"]["one"]
    assert set(latest) == {"observed_at", "attempted_at", "posts", "followers_label", "followers_observed_at"}
    assert latest["posts"] == [
        {"shortcode": CODE_A, "title": "다이소 북커버", "published_at": None,
         "views_label": "1.2만", "likes_label": "30", "comments_label": "4"},
        {"shortcode": CODE_B, "title": "", "published_at": None, "views_label": "880"},
    ]
    assert latest["followers_label"] == "1,234"
    assert history(tmp_path) == [{
        "schema": 1, "account": "one", "observed_at": "2026-11-28T07:01:00+00:00",
        "attempted_at": "2026-11-28T07:00:00+00:00", "followers_label": "1,234",
        "posts": [
            {"shortcode": CODE_A, "position": 0, "title": "다이소 북커버", "views_label": "1.2만",
             "likes_label": "30", "comments_label": "4"},
            {"shortcode": CODE_B, "position": 1, "title": "", "views_label": "880"},
        ],
    }]


def test_latest_file_has_only_existing_keys_without_followers(tmp_path):
    apply_publication_observations(tmp_path, ["one"], outcome(
        "2026-11-28T07:00:00+00:00", {"one": observed("2026-11-28T07:01:00+00:00", POSTS[:1],
                                                     followers_label="x" * 41)}))
    latest = json.loads((tmp_path / FILENAME).read_text("utf-8"))
    assert set(latest) == {"accounts"}
    assert set(latest["accounts"]["one"]) == {"observed_at", "attempted_at", "posts"}
    assert "followers_label" not in history(tmp_path)[0]


def test_same_observation_is_not_written_twice(tmp_path):
    run = outcome("2026-11-28T07:00:00+00:00", {"one": observed("2026-11-28T07:01:00+00:00", POSTS)})
    apply_publication_observations(tmp_path, ["one"], run)
    apply_publication_observations(tmp_path, ["one"], run)
    assert len(history(tmp_path)) == 1


def test_titles_with_unicode_line_separators_are_read_back_and_deduplicated(tmp_path):
    title = "a b c\x85d\x1ce"
    posts = [{"shortcode": CODE_A, "title": title, "views_label": "10"}]
    run = outcome("2026-11-28T07:00:00+00:00", {"one": observed("2026-11-28T07:01:00+00:00", posts)})
    apply_publication_observations(tmp_path, ["one"], run)
    apply_publication_observations(tmp_path, ["one"], run)
    assert " " in (tmp_path / HISTORY_FILENAME).read_text("utf-8")
    lines = read_publication_history(tmp_path)
    assert len(lines) == 1
    assert lines[0]["posts"][0]["title"] == title
    assert len(history(tmp_path)) == 1


def test_failed_or_older_attempts_do_not_append(tmp_path):
    apply_publication_observations(tmp_path, ["one"], outcome(
        "2026-11-28T07:00:00+00:00", {"one": {"failure": "browser_unavailable"}}))
    assert not (tmp_path / HISTORY_FILENAME).exists()
    apply_publication_observations(tmp_path, ["one"], outcome(
        "2026-11-28T08:00:00+00:00", {"one": observed("2026-11-28T08:01:00+00:00", POSTS)}))
    assert len(history(tmp_path)) == 1
    summary = apply_publication_observations(tmp_path, ["one"], outcome(
        "2026-11-28T06:00:00+00:00", {"one": observed("2026-11-28T06:01:00+00:00", POSTS)}))
    assert summary["accounts"]["one"]["status"] == "newer_observation_preserved"
    summary = apply_publication_observations(tmp_path, ["one"], outcome(
        "2026-11-28T09:00:00+00:00", {"one": observed("2026-11-28T09:01:00+00:00",
                                                     [{"shortcode": CODE_A, "views_label": None}])}))
    assert summary["accounts"]["one"]["status"] == "preserved"
    assert len(history(tmp_path)) == 1


def test_first_history_write_seeds_previous_snapshots(tmp_path):
    (tmp_path / FILENAME).write_text(json.dumps({"accounts": {
        "one": {"observed_at": "2026-11-27T07:01:00+00:00", "attempted_at": "2026-11-27T07:00:00+00:00",
                "posts": [{"shortcode": CODE_A, "title": "어제", "published_at": None, "views_label": "900"}]},
        "two": {"observed_at": "2026-11-27T07:02:00+00:00", "attempted_at": "2026-11-27T07:00:00+00:00",
                "posts": [{"shortcode": CODE_B, "title": "둘", "published_at": None, "views_label": "50"}]},
        "never": {"attempted_at": "2026-11-27T07:00:00+00:00", "failure": "profile_unavailable"},
    }}, ensure_ascii=False), "utf-8")
    apply_publication_observations(tmp_path, ["one"], outcome(
        "2026-11-28T07:00:00+00:00", {"one": observed("2026-11-28T07:01:00+00:00", POSTS)}))
    lines = history(tmp_path)
    assert [(line["account"], line["observed_at"], line.get("seed")) for line in lines] == [
        ("one", "2026-11-27T07:01:00+00:00", True),
        ("two", "2026-11-27T07:02:00+00:00", True),
        ("one", "2026-11-28T07:01:00+00:00", None),
    ]
    assert lines[0]["posts"] == [{"shortcode": CODE_A, "position": 0, "title": "어제", "views_label": "900"}]
    apply_publication_observations(tmp_path, ["two"], outcome(
        "2026-11-29T07:00:00+00:00", {"two": observed("2026-11-29T07:01:00+00:00", POSTS)}))
    assert len(history(tmp_path)) == 4


def test_history_failure_keeps_latest_save_and_summary(tmp_path, monkeypatch):
    def broken(*_):
        raise OSError("disk full")
    monkeypatch.setattr(performance, "_append_history", broken)
    summary = apply_publication_observations(tmp_path, ["one"], outcome(
        "2026-11-28T07:00:00+00:00", {"one": observed("2026-11-28T07:01:00+00:00", POSTS)}))
    assert summary["accounts"]["one"] == {"status": "updated", "observed_at": "2026-11-28T07:01:00+00:00",
                                          "posts": 2, "views": 2, "likes": 1, "comments": 1}
    saved = json.loads((tmp_path / FILENAME).read_text("utf-8"))["accounts"]["one"]
    assert saved["observed_at"] == "2026-11-28T07:01:00+00:00"


def test_broken_lines_are_skipped_and_appends_start_on_a_new_line(tmp_path):
    good = json.dumps({"schema": 1, "account": "one", "observed_at": "2026-11-27T07:01:00+00:00",
                       "attempted_at": None, "posts": []})
    (tmp_path / HISTORY_FILENAME).write_text(good + "\nnot json\n[1]\n" + good[:30], "utf-8")
    assert [line["account"] for line in read_publication_history(tmp_path)] == ["one"]
    apply_publication_observations(tmp_path, ["two"], outcome(
        "2026-11-28T07:00:00+00:00", {"two": observed("2026-11-28T07:01:00+00:00", POSTS)}))
    assert [line["account"] for line in read_publication_history(tmp_path)] == ["one", "two"]
    assert read_publication_history(tmp_path / "missing") == []


@pytest.mark.parametrize(("code", "expected"), [
    ("DVqS2RLklm4", datetime(2026, 3, 9, 10, 47, 53, tzinfo=timezone.utc)),
    (CODE_A, datetime(2025, 7, 1, 3, 4, 5, tzinfo=timezone.utc)),
    (CODE_B, datetime(2026, 11, 20, 21, 30, tzinfo=timezone.utc)),
])
def test_shortcode_decodes_publish_time(code, expected):
    decoded = datetime.fromisoformat(shortcode_published_at(code))
    assert abs(decoded - expected) <= timedelta(minutes=10)


@pytest.mark.parametrize("code", ["ENuk84TgAAA", "__________-", "short", None, "DVqS2RLklm!"])
def test_shortcode_outside_range_or_invalid_is_none(code):
    assert shortcode_published_at(code, now=datetime(2026, 11, 28, tzinfo=timezone.utc)) is None


def test_shortcode_before_2011_is_none(monkeypatch):
    monkeypatch.setattr(performance, "SHORTCODE_EPOCH_MS", 0)
    assert shortcode_published_at("AAAAAAAgAAA") is None


def test_shortcode_after_now_is_none():
    assert shortcode_published_at(CODE_B, now=datetime(2026, 11, 1, tzinfo=timezone.utc)) is None


def test_read_fills_missing_publish_time_with_source(tmp_path, monkeypatch):
    monkeypatch.setattr(performance, "read", lambda root: {"values": {"publication_accounts": ["one"]}})
    (tmp_path / FILENAME).write_text(json.dumps({"accounts": {"one": {
        "observed_at": "2026-11-28T07:01:00+00:00", "attempted_at": "2026-11-28T07:00:00+00:00",
        "posts": [{"shortcode": CODE_A, "title": "a", "published_at": "2025-07-02T00:00:00+00:00",
                   "views_label": "10"},
                  {"shortcode": CODE_B, "title": "b", "published_at": None, "views_label": "20"}],
    }}}), "utf-8")
    before = (tmp_path / FILENAME).read_bytes()
    posts = read_publication_performance(tmp_path)["accounts"][0]["posts"]
    assert [(post["published_at"], post["published_at_source"]) for post in posts] == [
        ("2025-07-02T00:00:00+00:00", "observed"),
        ("2026-11-20T21:30:00+00:00", "shortcode"),
    ]
    assert posts[1]["views"] == 20
    assert (tmp_path / FILENAME).read_bytes() == before

"""Small synthetic data folders for the performance archive, summary and hub tests."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import sqlite3
import uuid

from hotpost.publication_performance import (
    FILENAME, HISTORY_FILENAME, HISTORY_SCHEMA, SHORTCODE_ALPHABET, SHORTCODE_EPOCH_MS,
)

BASE = datetime(2026, 10, 1, 3, 0, tzinfo=timezone.utc)


def at(hours=0.0, days=0):
    return BASE + timedelta(days=days, hours=hours)


def iso(moment):
    return moment.isoformat()


def code_at(moment, salt=0):
    """A synthetic reel id whose embedded publish time is ``moment``."""
    value = ((int(moment.timestamp() * 1000) - SHORTCODE_EPOCH_MS) << 23) | salt
    chars = []
    for _ in range(11):
        chars.append(SHORTCODE_ALPHABET[value % 64])
        value //= 64
    return "".join(reversed(chars))


def write_installation(root, accounts):
    path = root / "monetization" / "state.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    value = {"revision": 1, "values": {"publication_accounts": accounts, "discovery_account": accounts[0],
                                       "storefront_url": "", "collection": "살림"}}
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE configuration(name TEXT PRIMARY KEY, value TEXT)")
        db.execute("INSERT INTO configuration VALUES('installation', ?)", (json.dumps(value, ensure_ascii=False),))


def write_registry(root, posts):
    root.mkdir(parents=True, exist_ok=True)
    (root / "reference-status.json").write_text(
        json.dumps({"schema_version": 1, "report": None, "posts": posts}, ensure_ascii=False), "utf-8")


def reference(username="creator", views=100_000, followers=20_000, rank_score=9.5, variants=None):
    entry = {"reference": {"username": username, "views": views, "followers": followers, "rank_score": rank_score},
             "production": {"state": "completed"}}
    if variants:
        entry["variants"] = {name: {"state": "completed"} for name in variants}
    return entry


def job(account, production, attempted=None, caption="다이소 북커버 써 봤어요. 정말 편해요", post_url=None,
        flag="platform_acknowledged", phase="submitted"):
    state = {"package": {"account": account, "shortcode": production, "caption": caption}, flag: True}
    if attempted is not None:
        state["share_attempted_at"] = attempted.timestamp()
    if post_url:
        state["post_url"] = post_url
    return phase, state


def write_jobs(root, jobs):
    path = root / "mobile-reels" / "jobs.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE jobs(id TEXT PRIMARY KEY, fingerprint TEXT UNIQUE, phase TEXT, value TEXT)")
        for phase, state in jobs:
            db.execute("INSERT INTO jobs VALUES (?,?,?,?)", (uuid.uuid4().hex, uuid.uuid4().hex, phase,
                                                            json.dumps(state, ensure_ascii=False)))


def post(code, views, title="", likes=None, comments=None):
    row = {"shortcode": code, "title": title, "views_label": str(views)}
    if likes is not None:
        row["likes_label"] = str(likes)
    if comments is not None:
        row["comments_label"] = str(comments)
    return row


def write_latest(root, accounts):
    """accounts: {name: (observed_at datetime, [post rows], extra dict)}"""
    root.mkdir(parents=True, exist_ok=True)
    saved = {name: {"observed_at": iso(moment), "attempted_at": iso(moment), "posts": rows, **extra}
             for name, (moment, rows, extra) in accounts.items()}
    (root / FILENAME).write_text(json.dumps({"accounts": saved}, ensure_ascii=False), "utf-8")


def write_history(root, lines):
    """lines: [(account, observed_at datetime, [post rows], followers_label or None)]"""
    root.mkdir(parents=True, exist_ok=True)
    text = ""
    for account, moment, rows, followers in lines:
        line = {"schema": HISTORY_SCHEMA, "account": account, "observed_at": iso(moment), "attempted_at": iso(moment)}
        if followers:
            line["followers_label"] = followers
        line["posts"] = [{"position": number, **row} for number, row in enumerate(rows)]
        text += json.dumps(line, ensure_ascii=False) + "\n"
    (root / HISTORY_FILENAME).write_text(text, "utf-8")


def snapshot(root):
    return {str(path.relative_to(root)): (path.stat().st_size, path.stat().st_mtime_ns)
            for path in sorted(root.rglob("*"))}

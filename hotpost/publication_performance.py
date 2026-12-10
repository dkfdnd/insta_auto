"""Public Instagram metrics observed on the registered posting accounts."""

import argparse
from datetime import datetime, timezone
from decimal import Decimal
import json
import os
from pathlib import Path
import re
import subprocess

from .installation_settings import read


METRICS = ("views", "likes", "comments")
SCALE = {"": 1, "천": 1_000, "만": 10_000, "억": 100_000_000,
         "K": 1_000, "M": 1_000_000, "B": 1_000_000_000}
COUNT = re.compile(r"(\d{1,12}(?:\.\d{1,3})?)\s*([천만억KMB]?)", re.IGNORECASE)
SHORTCODE = re.compile(r"[A-Za-z0-9_-]{11}")
FILENAME = "published-reels-performance.json"
HISTORY_FILENAME = "published-reels-performance-history.jsonl"
HISTORY_SCHEMA = 1
FAILURES = {"browser_unavailable", "instagram_restricted", "profile_unavailable", "no_visible_views"}
RESULT_PREFIX = "HOTPOST_PUBLICATION_PERFORMANCE="
SHORTCODE_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
SHORTCODE_EPOCH_MS = 1314220021721
EARLIEST_PUBLISHED_MS = int(datetime(2011, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
FOLLOWERS_LABEL_MAX = 40


def shortcode_published_at(code, now=None):
    """Decode the UTC publish time embedded in an Instagram media shortcode."""
    if not isinstance(code, str) or not SHORTCODE.fullmatch(code):
        return None
    value = 0
    for char in code:
        value = value * 64 + SHORTCODE_ALPHABET.index(char)
    millis = (value >> 23) + SHORTCODE_EPOCH_MS
    latest = (now or datetime.now(timezone.utc)).timestamp() * 1000
    if millis < EARLIEST_PUBLISHED_MS or millis > latest:
        return None
    return datetime.fromtimestamp(millis / 1000, timezone.utc).isoformat(timespec="seconds")


def _followers_label(value):
    if not isinstance(value, str):
        return None
    label = value.strip()
    return label if 0 < len(label) <= FOLLOWERS_LABEL_MAX else None


def _timestamp(value):
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is not None:
                return parsed.isoformat()
        except ValueError:
            pass
    return None


def _reel(row):
    if not isinstance(row, dict):
        return None
    code = row.get("shortcode")
    if not isinstance(code, str) or not SHORTCODE.fullmatch(code):
        return None
    title = row.get("title")
    item = {"shortcode": code, "title": title[:80] if isinstance(title, str) else "",
            "published_at": _timestamp(row.get("published_at"))}
    for key in METRICS:
        label = row.get(key + "_label")
        match = COUNT.fullmatch(label.strip().replace(",", "")) if isinstance(label, str) else None
        if not match:
            item[key] = None
            continue
        digits, unit = match.groups()
        item[key] = int(Decimal(digits) * SCALE[unit.upper()])
        if unit:
            item[key + "_label"] = label.strip()
    return item


def _saved_accounts(root):
    try:
        raw = json.loads((root / FILENAME).read_text("utf-8"))
    except FileNotFoundError:
        raw = {}
    snapshot = raw.get("accounts", {}) if isinstance(raw, dict) else {}
    return snapshot if isinstance(snapshot, dict) else {}


def read_publication_performance(root):
    """Return the most recent observation and refresh attempt for each connected account."""
    snapshot = _saved_accounts(root)
    result = []
    for username in read(root)["values"]["publication_accounts"]:
        saved = snapshot.get(username, {})
        observed = _timestamp(saved.get("observed_at")) if isinstance(saved, dict) else None
        rows = saved.get("posts", []) if observed else []
        posts = {}
        for row in rows if isinstance(rows, list) else []:
            item = _reel(row)
            if item:
                if item["published_at"]:
                    item["published_at_source"] = "observed"
                else:
                    decoded = shortcode_published_at(item["shortcode"])
                    if decoded:
                        item["published_at"] = decoded
                        item["published_at_source"] = "shortcode"
                posts.setdefault(item["shortcode"], item)
        attempt = _timestamp(saved.get("attempted_at")) if isinstance(saved, dict) else None
        failure = saved.get("failure") if attempt else None
        result.append({"username": username, "observed_at": observed, "posts": list(posts.values()),
                       "attempted_at": attempt, "refresh_failed": isinstance(failure, str) and failure in FAILURES})
    return {"accounts": result}


def _new_rows(raw, previous):
    old_by_code = {row["shortcode"]: row for row in previous if _reel(row)} if isinstance(previous, list) else {}
    rows = {}
    for raw_row in raw if isinstance(raw, list) else []:
        item = _reel(raw_row)
        if not item or item["shortcode"] in rows:
            continue
        old = old_by_code.get(item["shortcode"], {})
        rows[item["shortcode"]] = {
            "shortcode": item["shortcode"],
            "title": item["title"] or old.get("title", ""),
            "published_at": item["published_at"] or old.get("published_at"),
            **{key + "_label": raw_row[key + "_label"] for key in METRICS if item[key] is not None},
        }
        if len(rows) == 12:
            break
    return list(rows.values())


def read_publication_history(root):
    """Return the appended per-observation history, skipping unreadable or truncated lines."""
    try:
        text = (root / HISTORY_FILENAME).read_text("utf-8", errors="replace")
    except FileNotFoundError:
        return []
    lines = []
    # Split on "\n" only: titles may contain U+2028 and similar characters that
    # json.dumps(ensure_ascii=False) leaves unescaped but str.splitlines() would cut.
    for raw in text.split("\n"):
        try:
            line = json.loads(raw)
        except ValueError:
            continue
        if (isinstance(line, dict) and line.get("schema") == HISTORY_SCHEMA
                and isinstance(line.get("account"), str) and _timestamp(line.get("observed_at"))
                and isinstance(line.get("posts"), list)):
            lines.append(line)
    return lines


def _history_line(name, account, seed=False):
    observed = _timestamp(account.get("observed_at")) if isinstance(account, dict) else None
    if not observed:
        return None
    posts = []
    for row in account.get("posts", []) if isinstance(account.get("posts"), list) else []:
        item = _reel(row)
        if not item:
            continue
        post = {"shortcode": item["shortcode"], "position": len(posts), "title": item["title"]}
        if item["published_at"]:
            post["published_at"] = item["published_at"]
        post["views_label"] = row["views_label"] if item["views"] is not None else None
        for key in ("likes", "comments"):
            if item[key] is not None:
                post[key + "_label"] = row[key + "_label"]
        posts.append(post)
    line = {"schema": HISTORY_SCHEMA, "account": name, "observed_at": observed,
            "attempted_at": _timestamp(account.get("attempted_at"))}
    followers = _followers_label(account.get("followers_label"))
    if followers and _timestamp(account.get("followers_observed_at")) == observed:
        line["followers_label"] = followers
    if seed:
        line["seed"] = True
    line["posts"] = posts
    return line


def _append_history(root, before, updated):
    """Append one line per updated account; seed the last saved values on the first write."""
    path = root / HISTORY_FILENAME
    lines = []
    history = read_publication_history(root)
    if not history:  # 파일이 없거나, 생겼지만 한 줄도 못 쓴 경우에도 씨앗을 남긴다
        lines.extend(_history_line(name, account, seed=True) for name, account in before.items())
    lines.extend(updated)
    known = {(line["account"], line["observed_at"]) for line in history}
    text = ""
    for line in lines:
        if not line or (line["account"], line["observed_at"]) in known:
            continue
        known.add((line["account"], line["observed_at"]))
        text += json.dumps(line, ensure_ascii=False, separators=(",", ":")) + "\n"
    if not text:
        return
    with path.open("a+b") as stream:
        stream.seek(0, 2)
        if stream.tell():
            stream.seek(-1, 2)
            if stream.read(1) != b"\n":
                text = "\n" + text
        stream.write(text.encode("utf-8"))
        stream.flush()
        os.fsync(stream.fileno())


def apply_publication_observations(root, usernames, outcome):
    """Publish complete account results together and keep the last usable result on failure."""
    from .editing_adapter import _atomic_json
    from .state_lock import file_lock

    attempted = _timestamp(outcome["attempted_at"])
    if not attempted:
        raise ValueError("Invalid publication performance attempt time")
    observed_accounts = outcome["accounts"]
    summary = {}
    history = []
    with file_lock(root / "published-reels-performance.lock"):
        saved = _saved_accounts(root)
        before = dict(saved)
        for name in usernames:
            previous = saved.get(name, {})
            if not isinstance(previous, dict):
                previous = {}
            last_attempt = _timestamp(previous.get("attempted_at")) or _timestamp(previous.get("observed_at"))
            if last_attempt and datetime.fromisoformat(last_attempt) > datetime.fromisoformat(attempted):
                summary[name] = {"status": "newer_observation_preserved"}
                continue

            current = observed_accounts[name]
            observed = _timestamp(current.get("observed_at"))
            rows = _new_rows(current.get("posts", []), previous.get("posts", [])) if observed else []
            counts = {key: sum(key + "_label" in row for row in rows) for key in METRICS}
            if counts["views"]:
                saved[name] = {"observed_at": observed, "attempted_at": attempted, "posts": rows}
                followers = _followers_label(current.get("followers_label"))
                if followers:
                    saved[name].update(followers_label=followers, followers_observed_at=observed)
                elif _followers_label(previous.get("followers_label")) and _timestamp(previous.get("followers_observed_at")):
                    saved[name].update(followers_label=previous["followers_label"],
                                       followers_observed_at=previous["followers_observed_at"])
                history.append(name)
                summary[name] = {"status": "updated", "observed_at": observed, "posts": len(rows), **counts}
            else:
                failure = current.get("failure", "no_visible_views")
                if not isinstance(failure, str) or failure not in FAILURES:
                    failure = "no_visible_views"
                saved[name] = {**previous, "attempted_at": attempted, "failure": failure}
                summary[name] = {"status": "preserved", "reason": failure,
                                 "observed_at": previous.get("observed_at")}
        _atomic_json(root / FILENAME, {"accounts": saved})
        if history:
            try:
                _append_history(root, before, [_history_line(name, saved[name]) for name in history])
            except Exception:  # The history is supplementary; the latest snapshot is already saved.
                pass
    return {"attempted_at": attempted, "stop_reason": outcome.get("stop_reason"), "accounts": summary}


def observe_in_browser(usernames, profile=None):
    script_file = Path(__file__).resolve().parents[1] / "tools" / "publication_performance_browser.js"
    source = script_file.read_text("utf-8") + "\nawait observePublicationPerformance(" + json.dumps(usernames) + ");"
    prefix = ["aside", "repl"]
    if profile:
        prefix.extend(["--profile", profile])
    started = datetime.now(timezone.utc).isoformat()
    try:
        result = subprocess.run([*prefix, "--", source], capture_output=True,
                                text=True, encoding="utf-8", timeout=125)
        for line in result.stdout.splitlines():
            if result.returncode == 0 and line.startswith(RESULT_PREFIX):
                outcome = json.loads(line[len(RESULT_PREFIX):])
                if set(outcome["accounts"]) == set(usernames) and _timestamp(outcome["attempted_at"]):
                    return outcome
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError):
        pass
    return {"attempted_at": started, "stop_reason": "browser_unavailable",
            "accounts": {name: {"failure": "browser_unavailable"} for name in usernames}}


def main():
    from .config import load_settings

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", help="Already connected Aside Chrome profile ID")
    args = parser.parse_args()
    root = load_settings().data_dir
    account_names = read(root)["values"]["publication_accounts"]
    if not account_names:
        parser.error("No posting accounts are registered")
    summary = apply_publication_observations(root, account_names, observe_in_browser(account_names, args.profile))
    print(json.dumps(summary, ensure_ascii=True))


if __name__ == "__main__":
    main()

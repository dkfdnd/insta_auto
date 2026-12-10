"""작업실 입구 서버: 작업실별 게시용 서버로 들어가는 카드와 두 작업실의 성과 비교 화면.

읽기만 한다. 127.0.0.1 에만 열고 GET/HEAD 만 받는다. 작업실은 포트로 나누며(쿠키로 바꾸지 않는다)
작업실 목록은 Git 제외 폴더의 local/workspaces.json 에 둔다.

    python -m hotpost.workspace_hub [--port 8780] [--config <경로>]
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import combinations
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, build_opener

from .performance_summary import build_summary, two_sided_binomial  # noqa: F401 (이 모듈 이름으로도 쓴다)


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = ROOT / "local" / "workspaces.json"
PAGES_DIR = Path(__file__).resolve().parent / "workspace_hub_pages"
PAGES = {
    "/": ("hub.html", "text/html; charset=utf-8"),
    "/compare": ("compare.html", "text/html; charset=utf-8"),
    "/compare.js": ("compare.js", "text/javascript; charset=utf-8"),
    "/hub.css": ("hub.css", "text/css; charset=utf-8"),
}
LOCAL_HOSTS = {"localhost", "127.0.0.1"}
WORKSPACE_ID = re.compile(r"[a-z0-9_-]{1,32}")
LOCAL_URL = re.compile(r"http://(?:localhost|127\.0\.0\.1):\d{1,5}/?")
HEALTH_TIMEOUT_SECONDS = 1
GAP_WARNING_DAYS = 3
MINIMUM_MATCHES = 6
SIGNIFICANCE = 0.05
RANDOM_EDITIONS = {"B", "C"}
RANDOM_EDITION_NOTE = "구성이 무작위로 뽑혀 서로 다를 수 있음"
GAP_NOTE = "게시일이 3일 넘게 차이 나요"


class HubError(ValueError):
    """작업실 목록 파일 문제. 사용자에게 그대로 보여 줄 쉬운 한국어 문장을 담는다."""


def load_workspaces(path):
    path = Path(path)
    name = path.name
    try:
        raw = json.loads(path.read_text("utf-8-sig"))
    except FileNotFoundError:
        raise HubError(f"작업실 목록 파일({name})이 없어요. 파일을 만든 뒤 다시 열어 주세요.") from None
    except (OSError, UnicodeDecodeError, ValueError):
        raise HubError(f"작업실 목록 파일({name})을 읽지 못했어요. JSON 형식을 확인해 주세요.") from None
    items = raw.get("workspaces") if isinstance(raw, dict) else None
    if not isinstance(items, list) or not items:
        raise HubError(f"작업실 목록 파일({name})에 workspaces 목록을 한 개 이상 적어 주세요.")
    result, seen = [], set()
    for number, item in enumerate(items, 1):
        where = f"작업실 목록 {number}번째 항목"
        if not isinstance(item, dict):
            raise HubError(f"{where}은 {{ }} 묶음이어야 해요.")
        key, label, url, data_dir = (item.get(k) for k in ("id", "label", "url", "data_dir"))
        if not isinstance(key, str) or not WORKSPACE_ID.fullmatch(key) or key in seen:
            raise HubError(f"{where}의 id 는 겹치지 않는 영문 소문자·숫자로 적어 주세요.")
        if not isinstance(label, str) or not label.strip():
            raise HubError(f"{where}에 작업실 이름(label)을 적어 주세요.")
        if not isinstance(url, str) or not LOCAL_URL.fullmatch(url):
            raise HubError(f"{where}의 url 은 http://localhost:포트 형태로 적어 주세요.")
        if not isinstance(data_dir, str) or not data_dir.strip():
            raise HubError(f"{where}에 기록 폴더(data_dir)를 적어 주세요.")
        seen.add(key)
        folder = Path(data_dir)
        result.append({"id": key, "label": label.strip(), "url": url.rstrip("/"),
                       "data_dir": folder if folder.is_absolute() else (path.parent / folder).resolve()})
    return result


_LOCAL_OPENER = build_opener(ProxyHandler({}))  # 이 PC 안의 서버 확인이라 시스템 프록시를 거치지 않는다


def _running(url):
    try:
        with _LOCAL_OPENER.open(url + "/api/health", timeout=HEALTH_TIMEOUT_SECONDS) as response:
            return response.status == 200
    except Exception:
        return False


def hub_status(workspaces):
    with ThreadPoolExecutor(max_workers=max(1, len(workspaces))) as pool:
        running = list(pool.map(_running, [item["url"] for item in workspaces]))
    return {"workspaces": [{"id": item["id"], "label": item["label"], "url": item["url"], "running": state}
                           for item, state in zip(workspaces, running)],
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def _failure(error):
    if isinstance(error, (FileNotFoundError, NotADirectoryError)):
        return "기록 폴더를 찾지 못했어요. 작업실 목록의 data_dir 을 확인해 주세요."
    if isinstance(error, sqlite3.Error):
        return "기록 데이터베이스를 읽지 못했어요. 잠시 뒤 다시 열어 주세요."
    if isinstance(error, (ValueError, KeyError, TypeError)):
        return "기록 파일 형식이 예상과 달라 읽지 못했어요."
    return "기록을 읽는 중 문제가 생겼어요."


def verdict(wins, total):
    if total < MINIMUM_MATCHES:
        return "판단 이름"
    return "유력" if two_sided_binomial(wins, total) < SIGNIFICANCE else "차이 불분명"


def _side(workspace, upload):
    d7 = (upload.get("checkpoints") or {}).get("d7")
    return {"workspace": workspace["id"], "label": workspace["label"], "account": upload["account"],
            "shortcode": upload["shortcode"], "published_at": upload["published_at"],
            "d7_views": d7["views"] if d7 else None, "index_d7": upload.get("index_d7")}


def head_to_head(workspaces):
    """서로 다른 작업실에서 같은 원본·같은 편을 올린 쌍과 작업실 쌍별 전적."""
    matches, records = [], []
    readable = [item for item in workspaces if item.get("summary")]
    for left, right in combinations(readable, 2):
        wins = decided = 0
        for one in left["summary"]["uploads"]:
            for other in right["summary"]["uploads"]:
                if (not one["reference_shortcode"] or not one["edition"]
                        or (one["reference_shortcode"], one["edition"]) != (other["reference_shortcode"], other["edition"])):
                    continue
                a, b = _side(left, one), _side(right, other)
                winner = None
                if None not in (a["d7_views"], b["d7_views"], a["index_d7"], b["index_d7"]) and a["index_d7"] != b["index_d7"]:
                    winner = left["id"] if a["index_d7"] > b["index_d7"] else right["id"]
                    decided += 1
                    wins += winner == left["id"]
                gap = None
                if a["published_at"] and b["published_at"]:
                    gap = round(abs((datetime.fromisoformat(a["published_at"])
                                     - datetime.fromisoformat(b["published_at"])).total_seconds()) / 86400, 1)
                notes = []
                if gap is not None and gap > GAP_WARNING_DAYS:
                    notes.append(GAP_NOTE)
                if one["edition"] in RANDOM_EDITIONS:
                    notes.append(RANDOM_EDITION_NOTE)
                matches.append({"reference_shortcode": one["reference_shortcode"], "edition": one["edition"],
                                "left": a, "right": b, "winner": winner,
                                "result": "판정" if winner else "무판정", "gap_days": gap, "notes": notes})
        if decided:
            leader = left["id"] if wins * 2 > decided else right["id"] if wins * 2 < decided else None
        else:
            leader = None
        records.append({"left": left["id"], "right": right["id"], "left_wins": wins, "decided": decided,
                        "p_value": round(two_sided_binomial(wins, decided), 4) if decided else None,
                        "leader": leader, "verdict": verdict(wins, decided)})
    return matches, records


def comparison(workspaces, now=None):
    now = now or datetime.now(timezone.utc)
    results = []
    for item in workspaces:
        entry = {"id": item["id"], "label": item["label"]}
        try:
            if not item["data_dir"].is_dir():
                raise FileNotFoundError
            entry["summary"] = build_summary(item["data_dir"], item["label"], now=now)
        except Exception as error:  # 한 작업실이 실패해도 나머지는 보여 준다.
            entry["error"] = _failure(error)
        results.append(entry)
    matches, records = head_to_head(results)
    return {"workspaces": results, "head_to_head": matches, "records": records,
            "generated_at": now.isoformat(timespec="seconds")}


def make_hub_handler(config_path):
    config_path = Path(config_path)

    class Handler(BaseHTTPRequestHandler):
        server_version = "HotpostHub"

        def log_message(self, *_):
            pass

        def _send(self, status, body, kind):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, status, value):
            self._send(status, json.dumps(value, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def do_GET(self):
            host = (urlsplit("//" + (self.headers.get("Host") or "")).hostname or "").lower()
            if host not in LOCAL_HOSTS:
                return self._json(403, {"error": "이 PC의 브라우저에서만 열 수 있어요."})
            path = urlsplit(self.path).path
            if path in PAGES:
                name, kind = PAGES[path]
                return self._send(200, (PAGES_DIR / name).read_bytes(), kind)
            if path in ("/api/hub", "/api/comparison"):
                try:
                    workspaces = load_workspaces(config_path)
                except HubError as error:
                    return self._json(503, {"error": str(error)})
                return self._json(200, hub_status(workspaces) if path == "/api/hub" else comparison(workspaces))
            if path == "/api/health":
                return self._json(200, {"status": "ok"})
            return self._json(404, {"error": "없는 주소예요."})

        do_HEAD = do_GET

        def _not_allowed(self):
            self.send_response(405)
            self.send_header("Allow", "GET, HEAD")
            self.send_header("Content-Length", "0")
            self.end_headers()

        do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = _not_allowed

    return Handler


def main(argv=None):
    parser = argparse.ArgumentParser(description="작업실 입구와 성과 비교 화면(읽기 전용)")
    parser.add_argument("--port", type=int, default=8780)
    parser.add_argument("--config", default=str(DEFAULT_CONFIG), help="작업실 목록 파일(기본 local/workspaces.json)")
    args = parser.parse_args(argv)
    try:
        load_workspaces(args.config)
    except HubError as error:
        parser.exit(2, str(error) + "\n")
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_hub_handler(args.config))
    print(f"작업실 입구: http://localhost:{args.port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()

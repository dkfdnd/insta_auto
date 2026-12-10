"""Local calendar and run ledger for Codex's existing-Chrome cookie work."""
import argparse
from contextlib import closing, contextmanager
from datetime import datetime, time, timedelta, timezone
import json
from pathlib import Path
import re
import secrets
import sqlite3

KST = timezone(timedelta(hours=9))
ACCOUNTS = ("ggul_dol2", "mr.salrim", "ddong.out")
WINDOWS = ((540, 708), (708, 876), (876, 1044), (1044, 1212), (1212, 1380))
TICK = 30  # The scheduled checker runs on the hour and half hour.
TARGET_MIN, TARGET_MAX = 10, 20
BROWSER_WAIT = "Chrome 돌 프로필의 기존 Instagram 탭 연결 대기"
ACTIONS = {"like", "comment", "repost", "save"}
POST_ID = re.compile(r"/(?:p|reel|reels)/([A-Za-z0-9_-]+)/?")


def create_day(day, accounts, rng=None):
    rng = rng or secrets.SystemRandom()
    for slot, (start, end) in enumerate(WINDOWS, 1):
        minutes = rng.sample([m for m in range(540, 1380, TICK) if start <= m and m + TICK <= end],
                             len(accounts))
        for account, minute in zip(accounts, minutes):
            begin = datetime.combine(day, time(), KST)
            yield (f"{day}:{account}:{slot}", str(day), account,
                   int((begin + timedelta(minutes=minute)).timestamp()),
                   int((begin + timedelta(minutes=end)).timestamp()),
                   rng.randint(TARGET_MIN, TARGET_MAX))


class CookieWork:
    def __init__(self, root):
        self.path = Path(root) / "cookie-work.sqlite3"

    @contextmanager
    def _write(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.row_factory = sqlite3.Row
            db.executescript("""
                CREATE TABLE IF NOT EXISTS rounds (
                  id TEXT PRIMARY KEY, day TEXT, account TEXT, due INTEGER, deadline INTEGER,
                  target INTEGER, status TEXT DEFAULT 'scheduled', started INTEGER,
                  token TEXT, detail TEXT DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS posts (
                  account TEXT, post TEXT, run_id TEXT, actions TEXT, result TEXT,
                  PRIMARY KEY(account, post)
                );
                CREATE TABLE IF NOT EXISTS holds (account TEXT PRIMARY KEY, reason TEXT);
            """)
            db.execute("BEGIN IMMEDIATE")
            yield db

    def status(self, now=None):
        now = now or datetime.now(KST)
        if not self.path.is_file():
            return {"day": str(now.astimezone(KST).date()), "rounds": [], "holds": {}}
        with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            day = str(now.astimezone(KST).date())
            rows = db.execute("""SELECT id, account, due, deadline, target, status, detail
                                 FROM rounds WHERE day=? ORDER BY due""", (day,))
            return {"day": day, "rounds": [dict(row) for row in rows],
                    "holds": dict(db.execute("SELECT account, reason FROM holds"))}

    def tick(self, accounts, now=None, claim=True, *, peek=False, run_id=None):
        now = (now or datetime.now(KST)).astimezone(KST)
        accounts = tuple(a for a in ACCOUNTS if a in accounts)
        timestamp = int(now.timestamp())
        with self._write() as db:
            if db.execute("PRAGMA user_version").fetchone()[0] == 0:
                # Keep the times of previously planned rounds. Redraw only old pending targets.
                rng = secrets.SystemRandom()
                pending = db.execute("""SELECT id FROM rounds
                                        WHERE status='scheduled' AND deadline>? AND target<=10""",
                                     (timestamp,))
                db.executemany("UPDATE rounds SET target=? WHERE id=?",
                               [(rng.randint(TARGET_MIN, TARGET_MAX), row["id"]) for row in pending])
                db.execute("PRAGMA user_version=1")
            db.executemany("""INSERT OR IGNORE INTO rounds(id,day,account,due,deadline,target)
                              VALUES (?,?,?,?,?,?)""", create_day(now.date(), accounts))
            db.execute("""UPDATE rounds SET status='missed'
                          WHERE status='scheduled' AND deadline<=?""", (timestamp,))
            db.execute("""UPDATE rounds SET status='interrupted', detail='이전 실행 결과 확인 필요'
                          WHERE status='running' AND started<=?""", (timestamp - 30 * 60,))
            if not (claim or peek) or not accounts or db.execute("SELECT 1 FROM rounds WHERE status='running'").fetchone():
                return None
            row = next((row for row in db.execute("""
                SELECT * FROM rounds WHERE status='scheduled' AND due<=? AND deadline>?
                AND account NOT IN (SELECT account FROM holds) ORDER BY due
            """, (timestamp, timestamp)) if row["account"] in accounts
                        and (run_id is None or row["id"] == run_id)), None)
            if row is None:
                return None
            if peek:
                return {key: row[key] for key in ("id", "account", "due", "deadline", "target", "detail")}
            token = secrets.token_hex(16)
            db.execute("UPDATE rounds SET status='running',started=?,token=? WHERE id=?",
                       (timestamp, token, row["id"]))
            return {**dict(row), "status": "running", "token": token}

    def wait_for_browser(self, run_id, token=None, *, now=None):
        timestamp = int((now or datetime.now(KST)).timestamp())
        with self._write() as db:
            if token is None:
                row = db.execute("""SELECT * FROM rounds
                                    WHERE id=? AND status='scheduled' AND due<=? AND deadline>?""",
                                 (run_id, timestamp, timestamp)).fetchone()
                if row is None:
                    return {"status": "unavailable", "notify": False}
            else:
                row = self._running(db, run_id, token)
                if db.execute("SELECT 1 FROM posts WHERE run_id=?", (run_id,)).fetchone():
                    raise ValueError("게시물 예약 뒤에는 회차를 다시 대기시킬 수 없어요.")
            status = "scheduled" if row["deadline"] > timestamp else "missed"
            db.execute("""UPDATE rounds SET status=?, detail=?, started=NULL, token=NULL
                          WHERE id=?""", (status, BROWSER_WAIT, run_id))
            return {"status": status, "notify": row["detail"] != BROWSER_WAIT}

    def _running(self, db, run_id, token):
        row = db.execute("SELECT * FROM rounds WHERE id=? AND token=? AND status='running'",
                         (run_id, token)).fetchone()
        if row is None:
            raise ValueError("회차가 이미 종료되었거나 실행 권한이 없어요.")
        return row

    def reserve(self, run_id, token, url, actions):
        match = POST_ID.fullmatch(url)
        if not match or len(actions) not in (2, 3) or len(set(actions)) != len(actions) or not set(actions) <= ACTIONS:
            raise ValueError("게시물 주소 또는 선택한 반응을 확인하세요.")
        with self._write() as db:
            row = self._running(db, run_id, token)
            if datetime.now(KST).timestamp() >= row["deadline"]:
                raise ValueError("이 회차의 실행 시간이 지났어요.")
            count = db.execute("SELECT count(*) FROM posts WHERE run_id=?", (run_id,)).fetchone()[0]
            if count >= row["target"]:
                raise ValueError("회차 게시물 수를 이미 채웠어요.")
            result = db.execute("INSERT OR IGNORE INTO posts VALUES(?,?,?,?,NULL)",
                                (row["account"], match[1], run_id, json.dumps(actions)))
            return result.rowcount == 1

    def record(self, run_id, token, url, completed, comment_path):
        match = POST_ID.fullmatch(url)
        if not match:
            raise ValueError("게시물 주소를 확인하세요.")
        with self._write() as db:
            row = self._running(db, run_id, token)
            post = db.execute("SELECT actions,result FROM posts WHERE account=? AND post=? AND run_id=?",
                              (row["account"], match[1], run_id)).fetchone()
            if post is None or post["result"] is not None:
                raise ValueError("처리 중인 게시물을 찾을 수 없어요.")
            if len(set(completed)) != len(completed) or not set(completed) <= set(json.loads(post["actions"])):
                raise ValueError("확인된 반응이 선택한 반응과 일치하지 않아요.")
            if "comment" in completed and not re.fullmatch(rf"/p/{re.escape(match[1])}/c/[0-9]+/", comment_path):
                raise ValueError("등록된 댓글의 확인 주소가 필요해요.")
            db.execute("UPDATE posts SET result=? WHERE account=? AND post=?",
                       (json.dumps({"completed": completed, "comment_path": comment_path}),
                        row["account"], match[1]))

    def finish(self, run_id, token, result, reason):
        with self._write() as db:
            row = self._running(db, run_id, token)
            posts = db.execute("SELECT actions,result FROM posts WHERE run_id=?", (run_id,)).fetchall()
            verified = sum(bool(p["result"]) and
                           set(json.loads(p["actions"])) == set(json.loads(p["result"])["completed"])
                           for p in posts)
            if result == "complete" and verified != row["target"]:
                result = "partial"
            detail = f"{verified}/{row['target']}개 확인" + (f" · {reason[:160]}" if reason else "")
            db.execute("UPDATE rounds SET status=?,detail=? WHERE id=?", (result, detail, run_id))
            if result == "blocked":
                db.execute("INSERT OR REPLACE INTO holds VALUES (?,?)", (row["account"], reason[:160]))
            return {"status": result, "verified": verified, "target": row["target"]}

    def resume(self, account):
        with self._write() as db:
            return db.execute("DELETE FROM holds WHERE account=?", (account,)).rowcount == 1

    def seed(self, account, urls):
        """Remember posts already touched in the two manual pilot runs."""
        with self._write() as db:
            db.executemany("INSERT OR IGNORE INTO posts VALUES(?,?,'manual','[]','{}')",
                           [(account, m[1]) for url in urls if (m := POST_ID.fullmatch(url))])


def main():
    from .config import load_settings
    from .installation_settings import read

    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("plan", "peek", "status"):
        sub.add_parser(command)
    claim = sub.add_parser("claim")
    claim.add_argument("--id")
    browser_wait = sub.add_parser("wait-browser")
    browser_wait.add_argument("id")
    browser_wait.add_argument("--token")
    for command in ("reserve", "record", "finish"):
        step = sub.add_parser(command)
        step.add_argument("id")
        step.add_argument("token")
        if command != "finish":
            step.add_argument("url")
        if command == "reserve":
            step.add_argument("actions", nargs="+", choices=sorted(ACTIONS))
        elif command == "record":
            step.add_argument("--completed", nargs="*", default=[])
            step.add_argument("--comment-path", default="")
        else:
            step.add_argument("result", choices=("complete", "partial", "blocked"))
            step.add_argument("--reason", default="")
    resume = sub.add_parser("resume")
    resume.add_argument("account", choices=ACCOUNTS)
    seed = sub.add_parser("seed-manual")
    seed.add_argument("ledger", type=Path)
    args = parser.parse_args()
    root = load_settings().data_dir
    service = CookieWork(root)
    if args.command in ("claim", "peek", "plan"):
        accounts = read(root)["values"]["publication_accounts"]
        job = service.tick(accounts, claim=args.command == "claim", peek=args.command == "peek",
                           run_id=getattr(args, "id", None))
        response = service.status() if args.command == "plan" else job
    elif args.command == "wait-browser":
        response = service.wait_for_browser(args.id, args.token)
    elif args.command == "status":
        response = service.status()
    elif args.command == "reserve":
        response = {"reserved": service.reserve(args.id, args.token, args.url, args.actions)}
    elif args.command == "record":
        service.record(args.id, args.token, args.url, args.completed, args.comment_path)
        response = {"recorded": True}
    elif args.command == "resume":
        response = {"resumed": service.resume(args.account)}
    elif args.command == "seed-manual":
        prior = json.loads(args.ledger.read_text(encoding="utf-8"))
        if prior["account"] not in ACCOUNTS:
            parser.error("지원하지 않는 계정입니다.")
        service.seed(prior["account"], [p["url"] for p in prior["posts"] if p["completed"] or p["unconfirmed"]])
        response = {"seeded": prior["account"]}
    else:
        response = service.finish(args.id, args.token, args.result, args.reason)
    print(json.dumps(response, ensure_ascii=True))


if __name__ == "__main__":
    main()

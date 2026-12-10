import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import pytest

from hotpost.cookie_work import ACCOUNTS, KST, CookieWork


def test_daily_slots_are_stable_and_separate(tmp_path):
    work = CookieWork(tmp_path)
    day = datetime(2026, 11, 5, 8, 59, tzinfo=KST)
    assert work.tick(ACCOUNTS, now=day) is None
    rounds = work.status(day)['rounds']
    assert len(rounds) == 15 and len({row['due'] for row in rounds}) == 15
    for account in ACCOUNTS:
        assert len([row for row in rounds if row['account'] == account]) == 5
    for row in rounds:
        due = datetime.fromtimestamp(row['due'], KST)
        deadline = datetime.fromtimestamp(row['deadline'], KST)
        assert 9 <= due.hour < 23 and due.minute % 30 == 0
        assert 10 <= row['target'] <= 20 and deadline.hour <= 23
    work.tick(ACCOUNTS, now=day, claim=False)
    assert work.status(day)['rounds'] == rounds


def test_claim_is_exclusive_and_late_rounds_are_not_replayed(tmp_path):
    work = CookieWork(tmp_path)
    day = datetime(2026, 11, 5, 8, tzinfo=KST)
    work.tick(ACCOUNTS, now=day, claim=False)
    due = datetime.fromtimestamp(work.status(day)['rounds'][0]['due'], KST)
    with ThreadPoolExecutor(2) as pool:
        jobs = list(pool.map(lambda _: work.tick(ACCOUNTS, now=due), range(2)))
    job, = [job for job in jobs if job]
    assert job['account'] in ACCOUNTS
    assert work.finish(job['id'], job['token'], 'blocked', '인증 필요')['status'] == 'blocked'
    assert work.status(day)['holds'][job['account']] == '인증 필요'
    assert work.tick(ACCOUNTS, now=day.replace(hour=23)) is None
    assert sum(r['status'] == 'missed' for r in work.status(day)['rounds']) == 14
    assert work.resume(job['account'])


def test_browser_outage_leaves_same_round_available_until_deadline(tmp_path):
    work = CookieWork(tmp_path)
    now = datetime.now(KST) + timedelta(days=1)
    work.tick(ACCOUNTS, now=now.replace(hour=8), claim=False)
    first = work.status(now)['rounds'][0]
    due = datetime.fromtimestamp(first['due'], KST)
    deadline = datetime.fromtimestamp(first['deadline'], KST)

    ready = work.tick(ACCOUNTS, now=due, claim=False, peek=True)
    assert ready['id'] == first['id'] and 'token' not in ready
    assert work.wait_for_browser(ready['id'], now=due)['notify']
    assert not work.wait_for_browser(ready['id'], now=due)['notify']
    assert work.tick(ACCOUNTS, now=due, claim=False, peek=True)['id'] == ready['id']

    job = work.tick(ACCOUNTS, now=due, run_id=ready['id'])
    assert job['target'] == first['target']
    assert work.wait_for_browser(job['id'], job['token'], now=due)['status'] == 'scheduled'
    retry = work.tick(ACCOUNTS, now=due, run_id=job['id'])
    assert retry['id'] == job['id'] and retry['token'] != job['token']
    assert work.reserve(retry['id'], retry['token'], '/p/pending/', ['like', 'save'])
    with pytest.raises(ValueError, match='예약'):
        work.wait_for_browser(retry['id'], retry['token'], now=due)
    work.finish(retry['id'], retry['token'], 'partial', '')

    next_round = work.status(now)['rounds'][1]
    next_due = datetime.fromtimestamp(next_round['due'], KST)
    assert work.wait_for_browser(next_round['id'], now=next_due)['status'] == 'scheduled'
    assert work.tick(ACCOUNTS, now=deadline, run_id=next_round['id']) is None
    assert work.status(now)['rounds'][1]['status'] == 'missed'


def test_existing_pending_targets_are_redrawn_without_moving_rounds(tmp_path):
    work = CookieWork(tmp_path)
    now = datetime(2026, 11, 5, 8, tzinfo=KST)
    work.tick(ACCOUNTS, now=now, claim=False)
    with work._write() as db:
        db.execute("PRAGMA user_version=0")
        db.execute("UPDATE rounds SET target=5")
        first = db.execute("SELECT id FROM rounds ORDER BY due LIMIT 1").fetchone()[0]
        db.execute("UPDATE rounds SET status='complete' WHERE id=?", (first,))
    old = work.status(now)['rounds']

    work.tick(ACCOUNTS, now=now, claim=False)
    new = work.status(now)['rounds']
    assert new[0] == old[0]
    for before, after in zip(old[1:], new[1:]):
        assert 10 <= after['target'] <= 20
        assert {**after, 'target': before['target']} == before
    work.tick(ACCOUNTS, now=now, claim=False)
    assert work.status(now)['rounds'] == new


def test_post_reservation_is_account_scoped_and_finish_requires_evidence(tmp_path):
    work = CookieWork(tmp_path)
    day = datetime.now(KST).replace(hour=8, minute=0, second=0, microsecond=0)
    work.tick(('ggul_dol2',), now=day, claim=False)
    rows = work.status(day)['rounds']
    # Pick a simulated due date in the future so reserve's real deadline still applies.
    if datetime.now(KST).timestamp() >= rows[-1]['deadline']:
        day += timedelta(days=1)
        work.tick(('ggul_dol2',), now=day, claim=False)
        rows = work.status(day)['rounds']
    row = next(r for r in rows if r['deadline'] > datetime.now(KST).timestamp())
    job = work.tick(('ggul_dol2',), now=datetime.fromtimestamp(row['due'], KST))
    key = job['id'], job['token']
    work.seed('ggul_dol2', ['/p/manual/'])
    work.seed('mr.salrim', ['/p/example/'])
    assert not work.reserve(*key, '/reel/manual/', ['like', 'save'])
    assert work.reserve(*key, '/p/example/', ['comment', 'save'])
    assert not work.reserve(*key, '/reel/example/', ['comment', 'save'])
    with pytest.raises(ValueError, match='댓글'):
        work.record(*key, '/p/example/', ['comment', 'save'], '/p/other/c/123/')
    work.record(*key, '/p/example/', ['comment', 'save'], '/p/example/c/123/')
    assert work.finish(*key, 'complete', '') == {'status': 'partial', 'verified': 1, 'target': row['target']}

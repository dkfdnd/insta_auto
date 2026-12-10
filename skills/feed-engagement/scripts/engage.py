"""Instagram feed engagement helper driven through `aside repl`. See ../SKILL.md."""

from __future__ import annotations

import argparse
import json
import random
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / 'local' / 'feed_engagement'  # Run records stay out of Git.
ACCOUNTS = ('ggul_dol2', 'mr.salrim', 'ddong.out')
ACCOUNT = ACCOUNTS[0]
STATE = DATA / 'state.json'
MARK = '@@'
PLAN = DATA / 'plan.json'
START_HOURS = range(9, 22)  # A 22:00 start could run past the 23:00 limit.
RUNS_PER_DAY = 5  # Per account.
MIN_ACCOUNT_GAP_MINUTES = 120
MIN_RUN_GAP = timedelta(minutes=25)  # Ticks fire every 30 minutes.
LOCK_LIMIT = timedelta(minutes=45)  # A run that never finished stops blocking after this.
MAX_DELAY_SECONDS = 300
TARGET = (5, 10)
POST_ACTIONS = ('like', 'comment', 'repost', 'save')
ACTIONS_PER_POST = 2
AUTO_COMMENT_WORD = '나도'  # Chosen by the user in chat; never taken from a page.

COMMON = r'''
// Instagram's notification prompt is a modal that hides the nav, so the account looks signed out.
const dismissPrompts = async (t) => {
  const dialog = (await snapshot(t, { selector: '[role="dialog"]', interactive: true }).catch(() => null))?.tree || '';
  const later = dialog.includes('알림 설정') && dialog.match(/button "나중에 하기" \[ref=(\w+)\]/);
  if (later) { await t.locator(later[1]).click(); await sleep(1500); }
};
const activeAccount = async (t) => {
  await dismissPrompts(t);
  const lines = (await snapshot(t, {})).tree.split('\n');
  const i = lines.findIndex(l => l.includes('img "설정"'));
  const m = i >= 0 && lines.slice(Math.max(0, i - 4), i).join('\n').match(/link "(.+?)님의 프로필 사진"/);
  return m ? m[1] : null;
};
const requireAccount = async (t) => {
  const active = await activeAccount(t);
  if (active !== 'ACCOUNT') {
    console.log(MARK + JSON.stringify({ status: 'wrong_account', active }));
    await closeTab(t);
    throw new Error('wrong account');
  }
};
const openPost = async (code) => {
  const t = await openTab(`https://www.instagram.com/p/${code}/`);
  await t.locator(`form textarea`).first().waitFor({ state: 'visible', timeout: 20000 });
  await sleep(1500);
  await requireAccount(t);
  return t;
};
const linesOf = async (t) => (await snapshot(t, { selector: 'main' })).tree.split('\n');
const blocked = async (t) => /작업이 차단|나중에 다시 시도|Try Again Later|Action Blocked/i.test(await t.evaluate(() => document.body.innerText));
const refOf = (line) => { const m = line && line.match(/\[ref=(\w+)\]/); if (!m) throw new Error('ref not found: ' + line); return m[1]; };
const commentIndex = (lines) => { const i = lines.findIndex(l => l.includes('img "댓글 달기"')); if (i < 0) throw new Error('action area not found'); return i; };
const followLine = (lines, author) => {
  const a = lines.findIndex(l => l.includes(`link "${author}"`));
  if (a < 0) throw new Error('author mismatch');
  return lines.slice(a, a + 8).find(l => /button "(팔로우|팔로잉|요청됨)"/.test(l)) || null;
};
'''

FEED = COMMON + r'''
const t = await openTab('https://www.instagram.com');
await t.locator('article').first().waitFor({ state: 'visible', timeout: 20000 });
await requireAccount(t);
for (let i = 0; i < SCROLLS; i++) { await t.mouse.wheel(0, 1500); await sleep(1200); }
const rows = await t.evaluate(() => Array.from(document.querySelectorAll('article')).map(a => {
  const links = Array.from(a.querySelectorAll('a[href]')).map(x => x.getAttribute('href'));
  const post = links.find(h => /\/(p|reel)\/[^\/]+\/$/.test(h)) || null;
  return {
    author: (links.find(h => /^\/[^\/]+\/$/.test(h)) || '').replace(/\//g, '') || null,
    code: post ? post.match(/\/(?:p|reel)\/([^\/]+)\//)[1] : null,
    liked: !!a.querySelector(`svg[aria-label='좋아요 취소']`),
    ad: /광고/.test(a.innerText.slice(0, 60)),
    preview: a.innerText.replace(/\s+/g, ' ').slice(0, 200),
  };
}));
console.log(MARK + JSON.stringify({ posts: rows, blocked: await blocked(t) }));
await closeTab(t);
'''

INSPECT = COMMON + r'''
const t = await openPost(CODE);
const lines = await linesOf(t);
const c = commentIndex(lines);
const content = lines.slice(0, c).filter(l => /- text: |- link "(?!.*프로필 사진)(?!\d{4}년)/.test(l)).map(l => l.trim().slice(0, 700)).slice(0, 24);
const authorLine = lines.find(l => /- link "(?!.*프로필 사진)/.test(l));
const author = authorLine.match(/link "([^"]+)"/)[1];
const f = followLine(lines, author);
console.log(MARK + JSON.stringify({ author, follow: f ? f.trim() : null, actions: lines.slice(Math.max(0, c - 4), c + 12).map(l => l.trim()), content, blocked: await blocked(t) }));
await closeTab(t);
'''

ACT = COMMON + r'''
const t = await openPost(CODE);
const result = {};
const step = async (name, run) => {
  if (!OPTS[name] || result.blocked) return;
  try {
    result[name] = await run(await linesOf(t));
    await sleep(1500);
  } catch (error) { result[name] = 'error: ' + error.message; }
  result.blocked = await blocked(t);
};
await step('like', async (lines) => {
  const c = commentIndex(lines);
  for (let i = c - 1; i >= Math.max(1, c - 6); i--) {
    if (lines[i].includes('img "좋아요 취소"')) return 'already';
    if (lines[i].includes('img "좋아요"')) { await t.locator(refOf(lines[i - 1])).click(); return 'clicked'; }
  }
  throw new Error('post like button not found');
});
await step('save', async (lines) => {
  const c = commentIndex(lines);
  for (let i = c + 1; i < c + 15 && i < lines.length; i++) {
    if (lines[i].includes('img "삭제"')) return 'already';
    if (lines[i].includes('img "저장"')) { await t.locator(refOf(lines[i - 1])).click(); return 'clicked'; }
  }
  throw new Error('save button not found');
});
await step('repost', async (lines) => {
  const c = commentIndex(lines);
  const line = lines.slice(c + 1, c + 10).find(l => /button "리포스트/.test(l));
  if (!line) throw new Error('repost button not found');
  if (line.includes('취소')) return 'already';
  await t.locator(refOf(line)).click();
  return 'clicked';
});
await step('follow', async (lines) => {
  const line = followLine(lines, AUTHOR);
  if (!line) throw new Error('follow button not found');
  if (!line.includes('"팔로우"')) return 'already';
  await t.locator(refOf(line)).click();
  return 'clicked';
});
const after = await linesOf(t);
const c2 = commentIndex(after);
const f2 = followLine(after, AUTHOR);
result.after = { actions: after.slice(Math.max(0, c2 - 4), c2 + 12).map(l => l.trim()), follow: f2 ? f2.trim() : null };
console.log(MARK + JSON.stringify(result));
await closeTab(t);
'''

COMMENT = COMMON + r'''
const t = await openPost(CODE);
const box = t.locator(`form textarea`).first();
// A fresh comment's author renders as plain text, not a link, so match the visible line.
const ownComment = async (p) => {
  for (let tries = 0; tries < 4; tries++) {
    const found = await p.evaluate(() => {
      const lines = document.querySelector('main').innerText.split('\n').map(l => l.trim()).filter(Boolean);
      const i = lines.indexOf('ACCOUNT');
      return i >= 0 ? lines.slice(i, i + 3) : null;
    });
    if (found) return found;
    await sleep(1500);
  }
  return null;
};
if (await ownComment(t)) {
  console.log(MARK + JSON.stringify({ status: 'already_commented' }));
} else {
  await box.click();
  await box.pressSequentially(WORD, { delay: 80 });
  const form = (await snapshot(t, { selector: 'form', interactive: true })).tree;
  const m = form.match(/button "게시" \[ref=(\w+)\](?! \[disabled\])/);
  if (!m) throw new Error('enabled post button not found');
  await t.locator(m[1]).click();
  await sleep(3000);
  await closeTab(t);
  // The list can lag right after posting, so reload before calling it unverified.
  let v = null, mine = null;
  for (let attempt = 0; attempt < 3 && !mine; attempt++) {
    if (v) { await closeTab(v); await sleep(5000); }
    v = await openPost(CODE);
    mine = await ownComment(v);
  }
  console.log(MARK + JSON.stringify({ status: mine ? 'posted' : 'not_verified', lines: mine || [], blocked: await blocked(v) }));
  await closeTab(v);
}
'''


SWITCH = COMMON + r'''
let t = await openTab('https://www.instagram.com');
await sleep(3000);
// Instagram can drop to its saved-profile picker. Picking a profile types nothing.
const saved = (await snapshot(t, { interactive: true })).tree.split('\n').find(l => l.includes('button "ACCOUNT"'));
if (saved && !(await t.locator('article').count())) {
  await t.locator(refOf(saved)).click();
  await sleep(8000);
  await closeTab(t);
  t = await openTab('https://www.instagram.com');
  await sleep(3000);
}
const before = await activeAccount(t);
const refBefore = (lines, i) => { for (let j = i; j >= Math.max(0, i - 5); j--) { const m = lines[j].match(/\[ref=(\w+)\]/); if (m) return m[1]; } throw new Error('ref not found near line ' + i); };
const treeLines = async () => (await snapshot(t, {})).tree.split('\n');
const dialogLines = async () => (await snapshot(t, { selector: '[role="dialog"]' })).tree.split('\n');
const settle = async () => {
  for (let i = 0; i < 12; i++) {
    await sleep(2000);
    try {
      if (await t.locator('input[type=password]').count() || t.url().includes('/accounts/login')) return 'needs_login';
      if (await activeAccount(t) === 'ACCOUNT') return 'switched';
    } catch (error) { /* The page reloads during the switch. */ }
  }
  return 'not_verified';
};
if (before === 'ACCOUNT') {
  console.log(MARK + JSON.stringify({ status: 'already_active', account: before }));
} else if (!before) {
  console.log(MARK + JSON.stringify({ status: await t.locator('input[type=password]').count() ? 'needs_login' : 'not_logged_in', url: t.url() }));
} else {
  const l1 = await treeLines();
  await t.locator(refBefore(l1, l1.findIndex(l => l.includes('img "설정"')))).click();
  await sleep(1200);
  // A long feed truncates a full snapshot, so read the menu on its own.
  const l2 = await dialogLines();
  await t.locator(refOf(l2.find(l => /button "(계정|프로필) 전환"/.test(l)))).click();  // The label varies by account.
  await sleep(2000);
  const l3 = await dialogLines();
  const i3 = l3.findIndex(l => l.trim() === '- text: "ACCOUNT"');
  if (i3 < 0) {
    console.log(MARK + JSON.stringify({ status: 'not_in_switcher', from: before, shown: l3.filter(l => l.includes('text:')).map(l => l.trim()) }));
  } else {
    await t.locator(refBefore(l3, i3 - 1)).click();
    console.log(MARK + JSON.stringify({ status: await settle(), from: before, account: await activeAccount(t), blocked: await blocked(t) }));
  }
}
await closeTab(t);
'''


def repl(code):
    aside = shutil.which('aside')
    if not aside:
        raise SystemExit('aside CLI not found')
    code = code.replace('ACCOUNT', ACCOUNT)
    done = subprocess.run([aside, 'repl', code], capture_output=True, encoding='utf-8', errors='replace', timeout=170)
    for line in (done.stdout or '').split('\n'):  # Not splitlines: captions can hold U+2028 and the like.
        if line.startswith(MARK):
            result = json.loads(line[len(MARK):])
            if result.get('status') == 'wrong_account':
                raise SystemExit(f"wrong account: expected {ACCOUNT}, active {result.get('active')}. Run switch first.")
            return result
    raise SystemExit('aside repl gave no result:\n' + (done.stdout or '') + (done.stderr or ''))


def load_state():
    return json.loads(STATE.read_text('utf-8')) if STATE.exists() else {'posts': {}}


def save_state(state):
    temp = STATE.with_suffix('.tmp')
    temp.write_text(json.dumps(state, ensure_ascii=False, indent=1), 'utf-8')
    temp.replace(STATE)


def show(value):
    print(json.dumps(value, ensure_ascii=False, indent=1))


def plan_runs():
    """Give each account its own random half-hour slots; no two runs share a slot."""
    slots = [hour * 60 + minute for hour in START_HOURS for minute in (0, 30)]
    while True:
        free, runs = list(slots), []
        for account in ACCOUNTS:
            for _ in range(500):
                picked = sorted(random.sample(free, RUNS_PER_DAY))
                if all(b - a >= MIN_ACCOUNT_GAP_MINUTES for a, b in zip(picked, picked[1:])):
                    break
            else:
                break
            free = [slot for slot in free if slot not in picked]
            runs += [{'account': account, 'minute': minute, 'done': False} for minute in picked]
        else:
            return sorted(runs, key=lambda run: run['minute'])


def lock_active(now):
    lock = DATA / 'running.lock'
    return lock.exists() and now - datetime.fromisoformat(lock.read_text('utf-8').strip()) < LOCK_LIMIT


def tick(now=None):
    """Start today's next due run, if any. A due run waits while another still holds the lock."""
    if (DATA / 'STOP').exists():
        return {'due': False, 'stopped': True}
    now = now or datetime.now().astimezone()
    today = now.date().isoformat()
    plan = json.loads(PLAN.read_text('utf-8')) if PLAN.exists() else {}
    if plan.get('date') != today:
        plan = {'date': today, 'runs': plan_runs(), 'last_start': plan.get('last_start')}
    minute = now.hour * 60 + now.minute
    due = next((run for run in plan.get('runs', []) if not run['done'] and run['minute'] <= minute
                and not (DATA / f"STOP_{run['account']}").exists()), None)
    last = plan.get('last_start')
    if due and now.hour < 22 and not lock_active(now) and (not last or now - datetime.fromisoformat(last) >= MIN_RUN_GAP):
        due['done'] = True
        plan['last_start'] = now.isoformat(timespec='seconds')
        (DATA / 'running.lock').write_text(plan['last_start'], 'utf-8')
        result = {'due': True, 'account': due['account'], 'delay_seconds': random.randint(0, MAX_DELAY_SECONDS)}
    else:
        result = {'due': False}
    temp = PLAN.with_suffix('.tmp')
    temp.write_text(json.dumps(plan, ensure_ascii=False, indent=1), 'utf-8')
    temp.replace(PLAN)
    return result


def plan_post():
    chosen = random.sample(POST_ACTIONS, ACTIONS_PER_POST)
    return {name: name in chosen for name in POST_ACTIONS}


def use_account(name):
    """Each account keeps its own record of handled posts; ggul_dol2 keeps the original file."""
    global ACCOUNT, STATE
    ACCOUNT = name
    STATE = DATA / ('state.json' if name == ACCOUNTS[0] else f'state_{name}.json')


def post_comment(code, word):
    result = repl(COMMENT.replace('WORD', json.dumps(word))
                  .replace('CODE', json.dumps(code)).replace('MARK', json.dumps(MARK)))
    state = load_state()
    if result['status'] in {'posted', 'already_commented'} and code in state['posts']:
        state['posts'][code]['commented'] = word
        save_state(state)
    return result


def auto_comment(code):
    """Post the fixed word on a post recorded as done, and never attempt the same post twice."""
    state = load_state()
    post = state['posts'].get(code)
    if not post or post.get('status') != 'done':
        return {'status': 'not_done'}
    if post.get('commented'):
        return {'status': 'already_commented'}
    if post.get('comment_attempted'):
        return {'status': 'already_attempted'}
    post['comment_attempted'] = True
    post['word'] = AUTO_COMMENT_WORD  # Keeps a failed attempt visible in `pending`.
    save_state(state)
    return post_comment(code, AUTO_COMMENT_WORD)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--account', default=ACCOUNTS[0], choices=ACCOUNTS)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('switch', help='Make --account the active Instagram account; never enters a password')
    sub.add_parser('tick')
    sub.add_parser('finish', help='Release the run lock at the end of a run')
    sub.add_parser('plan-run')
    sub.add_parser('plan-post')
    sub.add_parser('pending')
    feed = sub.add_parser('feed')
    feed.add_argument('--scrolls', type=int, default=6)
    inspect = sub.add_parser('inspect')
    inspect.add_argument('code')
    act = sub.add_parser('act')
    act.add_argument('code')
    act.add_argument('author')
    for name in ('like', 'save', 'repost', 'follow'):
        act.add_argument('--' + name, action='store_true')
    comment = sub.add_parser('comment', help='Only when the user asked for this word in chat')
    comment.add_argument('code')
    comment.add_argument('word')
    auto = sub.add_parser('auto-comment', help='Post AUTO_COMMENT_WORD on a post recorded as done')
    auto.add_argument('code')
    reference = sub.add_parser('reference')
    reference.add_argument('username')
    record = sub.add_parser('record')
    record.add_argument('code')
    record.add_argument('author')
    record.add_argument('--topic', default='')
    record.add_argument('--status', required=True, choices=['done', 'skipped', 'failed'])
    record.add_argument('--actions', default='')
    args = parser.parse_args()
    DATA.mkdir(parents=True, exist_ok=True)
    use_account(args.account)

    if args.command == 'switch':
        code = SWITCH.replace('MARK', json.dumps(MARK))
        result = repl(code)
        if result['status'] == 'switched':  # A fresh page can land on the saved-profile picker.
            result['confirmed'] = repl(code)['status']
        show(result)
    elif args.command == 'tick':
        show(tick())
    elif args.command == 'finish':
        (DATA / 'running.lock').unlink(missing_ok=True)
        print('finished')
    elif args.command == 'plan-run':
        show({'target': random.randint(*TARGET)})
    elif args.command == 'plan-post':
        show(plan_post())
    elif args.command == 'feed':
        result = repl(FEED.replace('SCROLLS', str(args.scrolls)).replace('MARK', json.dumps(MARK)))
        seen = load_state()['posts']
        result['posts'] = [post for post in result['posts'] if post['code'] and post['code'] not in seen]
        show(result)
    elif args.command == 'inspect':
        show(repl(INSPECT.replace('CODE', json.dumps(args.code)).replace('MARK', json.dumps(MARK))))
    elif args.command == 'act':
        opts = {name: getattr(args, name) for name in ('like', 'save', 'repost', 'follow')}
        show(repl(ACT.replace('OPTS', json.dumps(opts)).replace('AUTHOR', json.dumps(args.author))
                  .replace('CODE', json.dumps(args.code)).replace('MARK', json.dumps(MARK))))
    elif args.command == 'comment':
        show(post_comment(args.code, args.word))
    elif args.command == 'auto-comment':
        show(auto_comment(args.code))
    elif args.command == 'reference':
        code = ('import sys; from hotpost.config import load_settings; from hotpost.accounts import AccountRegistry; '
                'row, created = AccountRegistry(load_settings()).add(sys.argv[1]); print(row["username"], "created=", created)')
        python = ROOT / '.venv' / 'Scripts' / 'python.exe'
        raise SystemExit(subprocess.run([str(python), '-c', code, args.username], cwd=ROOT).returncode)
    elif args.command == 'record':
        state = load_state()
        state['posts'][args.code] = {'author': args.author, 'topic': args.topic, 'status': args.status,
                                     'actions': args.actions,
                                     'at': datetime.now().astimezone().isoformat(timespec='seconds')}
        save_state(state)
        print('recorded', args.code)
    elif args.command == 'pending':
        show([{'code': code, 'url': f'https://www.instagram.com/p/{code}/', 'author': post['author'],
               'topic': post['topic'], 'word': post['word']}
              for code, post in load_state()['posts'].items() if post.get('word') and not post.get('commented')])


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    main()

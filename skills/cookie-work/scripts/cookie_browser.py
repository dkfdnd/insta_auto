"""Aside browser reads the cookie-work round needs beyond feed-engagement's engage.py. See ../SKILL.md."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'feed-engagement' / 'scripts'))
import engage  # noqa: E402

# Read-only: the permalink of this account's own comment, which `cookie_work record` needs as proof.
COMMENT_PATH = engage.COMMON + r'''
const t = await openPost(CODE);
let found = [];
for (let tries = 0; tries < 4 && !found.length; tries++) {
  found = await t.evaluate(() => {
    const code = CODE;
    const own = (a) => {
      for (let el = a, depth = 0; el && depth < 8; el = el.parentElement, depth++) {
        const lines = el.innerText.split('\n').map(l => l.trim()).filter(Boolean);
        if (lines.length > 12) return false;
        if (lines[0] === 'ACCOUNT') return true;
      }
      return false;
    };
    const pattern = new RegExp('^/p/' + code + '/c/[0-9]+/$');
    return Array.from(document.querySelectorAll('main a[href]'))
      .map(a => [a, new URL(a.href).pathname])
      .filter(([a, path]) => pattern.test(path) && own(a))
      .map(([, path]) => path);
  });
  if (!found.length) await sleep(1500);
}
console.log(MARK + JSON.stringify({ paths: [...new Set(found)], blocked: await blocked(t) }));
await closeTab(t);
'''


# Read-only: suggested posts ("회원님을 위한 추천") from the main feed. The feed drops posts that
# scroll out of view, so rows are collected after every scroll step.
FEED = engage.COMMON + r'''
const t = await openTab('https://www.instagram.com');
await t.locator('article').first().waitFor({ state: 'visible', timeout: 20000 });
await requireAccount(t);
const rows = new Map();
const collect = async () => {
  const found = await t.evaluate(() => Array.from(document.querySelectorAll('main article')).flatMap(a => {
    const time = a.querySelector('a[href^="/p/"] time, a[href^="/reel/"] time');
    const href = time && time.closest('a').getAttribute('href');
    const m = href && href.match(/^\/(?:p|reel)\/([A-Za-z0-9_-]+)\//);
    if (!m) return [];
    return [{
      code: m[1],
      author: a.innerText.split('\n')[0].split(' 및 ')[0].trim(),  // Collabs read "a 및 b".
      recommended: Array.from(a.querySelectorAll('span')).some(s => s.textContent.trim() === '회원님을 위한 추천'),
      ad: /광고|Sponsored/.test(a.innerText.slice(0, 80)),
      preview: a.innerText.replace(/\s+/g, ' ').slice(0, 160),
    }];
  }));
  for (const row of found) if (!rows.has(row.code)) rows.set(row.code, row);
};
await collect();
for (let i = 0; i < SCROLLS; i++) { await t.mouse.wheel(0, 3000); await sleep(900); await collect(); }
const all = [...rows.values()];
console.log(MARK + JSON.stringify({ seen: all.length, posts: all.filter(r => r.recommended && !r.ad && r.author !== 'ACCOUNT'), blocked: await blocked(t) }));
await closeTab(t);
'''

# Read-only: the repost button keeps its "리포스트" label; only a checkmark path inside it shows the state.
REPOST_STATE = engage.COMMON + r'''
const t = await openPost(CODE);
const state = await t.evaluate(() => {
  const buttons = Array.from(document.querySelectorAll('main [role="button"], main button'))
    .filter(b => b.querySelector(`svg[aria-label='리포스트']`));
  return buttons.length ? buttons.some(b => b.querySelector(`path[d*='m-5.205-.51']`)) : null;
});
console.log(MARK + JSON.stringify({ reposted: state, blocked: await blocked(t) }));
await closeTab(t);
'''

LOCK = engage.DATA / 'running.lock'  # Shared with feed-engagement: both drive the one Aside Instagram.
OWNER = engage.DATA / 'cookie_work.owner'  # Holds the timestamp this routine wrote into LOCK.


def lock():
    """Take or refresh the shared lock; refuse while a feed-engagement run holds it."""
    now = datetime.now().astimezone()
    ours = OWNER.exists() and LOCK.exists() and OWNER.read_text('utf-8') == LOCK.read_text('utf-8')
    if not ours and engage.lock_active(now):
        return {'locked': False, 'reason': 'feed-engagement run in progress'}
    stamp = now.isoformat(timespec='seconds')
    engage.DATA.mkdir(parents=True, exist_ok=True)
    LOCK.write_text(stamp, 'utf-8')
    OWNER.write_text(stamp, 'utf-8')
    return {'locked': True}


def unlock():
    ours = OWNER.exists() and LOCK.exists() and OWNER.read_text('utf-8') == LOCK.read_text('utf-8')
    if ours:
        LOCK.unlink()
    OWNER.unlink(missing_ok=True)
    return {'unlocked': ours}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--account', default=engage.ACCOUNTS[0], choices=engage.ACCOUNTS)
    sub = parser.add_subparsers(dest='command', required=True)
    path = sub.add_parser('comment-path', help="Find this account's own comment permalink on a post")
    path.add_argument('code')
    feed = sub.add_parser('feed', help='Suggested, non-ad posts from the main feed (read-only)')
    feed.add_argument('--scrolls', type=int, default=30)
    state = sub.add_parser('repost-state', help='Whether this account already reposted a post (read-only)')
    state.add_argument('code')
    sub.add_parser('lock', help='Take or refresh the Aside lock shared with feed-engagement')
    sub.add_parser('unlock', help='Release the lock if this routine holds it')
    args = parser.parse_args()
    if args.command == 'lock':
        return engage.show(lock())
    if args.command == 'unlock':
        return engage.show(unlock())
    engage.use_account(args.account)
    if args.command == 'feed':
        return engage.show(engage.repl(FEED.replace('SCROLLS', str(args.scrolls)).replace('MARK', json.dumps(engage.MARK))))
    script = REPOST_STATE if args.command == 'repost-state' else COMMENT_PATH
    result = engage.repl(script.replace('CODE', json.dumps(args.code)).replace('MARK', json.dumps(engage.MARK)))
    engage.show(result)


if __name__ == '__main__':
    main()

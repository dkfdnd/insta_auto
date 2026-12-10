"""Cookie-work and feed engagement in the one open Instagram home-feed tab, by Playwright clicks only.
See ../SKILL.md and ../../feed-engagement/SKILL.md.

User rule (2026-11-18): "이상한 스크립트같은거 쓰지말고 플레이라이트로 하나하나 누르면서 쿠키작업해.
그리고 작업마다 1~2초정도의 랜덤 대기를 하고." So nothing here opens a post URL directly or clicks
through page JavaScript. Every step happens in the feed tab a person would use: scroll, click the
post's own buttons, type the comment key by key, with a random 1-2 s pause before and after each action.
Page JavaScript is used only to read state (which posts are on screen, repost checkmark).
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
ACCOUNTS = ('ggul_dol2', 'mr.salrim', 'ddong.out')
MARK = '@@'
SEEN = ROOT / 'local' / 'cookie_work'

COMMON = r'''
const pause = async () => { await sleep(1000 + Math.floor(Math.random() * 1000)); };
const emit = (value) => console.log(MARK + JSON.stringify(value));
const HOME = /^https:\/\/www\.instagram\.com\/(\?.*)?$/;
const tabsNow = await listBrowserTabs();
const feedTab = tabsNow.find(t => HOME.test(t.url || ''))
  || tabsNow.find(t => /^https:\/\/www\.instagram\.com\//.test(t.url || ''));
const pg = feedTab ? await attachBrowserTab(feedTab.targetId) : await openTab('https://www.instagram.com/');
const clickTarget = async (locator) => {
  if (cookieMode) {
    await locator.scrollIntoViewIfNeeded();
    const box = await locator.boundingBox();
    if (box) {
      const point = {
        x: box.x + box.width * (0.35 + Math.random() * 0.3),
        y: box.y + box.height * (0.35 + Math.random() * 0.3),
      };
      const hitsTarget = await locator.evaluate((el, { x, y }) =>
        !el.closest('[disabled], [aria-disabled="true"], [inert]') &&
        el.contains(el.ownerDocument.elementFromPoint(x, y)), point);
      if (hitsTarget) {
        await pg.mouse.click(point.x, point.y);
        return;
      }
    }
  }
  await locator.click();
};
const blockedNow = async () => /작업이 차단|나중에 다시 시도|Try Again Later|Action Blocked|요청이 너무 많|HTTP ERROR 429/i
  .test(await pg.evaluate(() => document.body ? document.body.innerText : ''))
  || /\/challenge\/|\/accounts\/login|\/accounts\/suspended/.test(pg.url());
const refAt = (line) => { const m = line && line.match(/\[ref=(\w+)\]/); return m ? m[1] : null; };
const refBefore = (lines, i) => { for (let j = i; j >= Math.max(0, i - 4); j--) { const r = refAt(lines[j]); if (r) return r; } return null; };
const activeAccount = async () => {
  const dialog = (await snapshot(pg, { selector: '[role="dialog"]', interactive: true }).catch(() => null))?.tree || '';
  const later = dialog.includes('알림 설정') && dialog.match(/button \x22나중에 하기\x22 \[ref=(\w+)\]/);
  if (later) { await pause(); await pg.locator(later[1]).click(); await pause(); }
  const lines = (await snapshot(pg, {})).tree.split('\n');
  const i = lines.findIndex(l => l.includes('img \x22설정\x22'));
  const m = i >= 0 && lines.slice(Math.max(0, i - 4), i).join('\n').match(/link \x22(.+?)님의 프로필 사진\x22/);
  return m ? m[1] : null;
};
const articleSel = (code) => `main article:has(a[href=\x22/p/${code}/\x22]), main article:has(a[href=\x22/reel/${code}/\x22])`;
const articleLines = async (code) => (await snapshot(pg, { selector: articleSel(code), interactive: true })).tree.split('\n');
const repostState = async (code) => pg.evaluate((sel) => {
  const a = document.querySelector(sel);
  if (!a) return null;
  const buttons = Array.from(a.querySelectorAll('[role=\x22button\x22], button')).filter(b => b.querySelector(`svg[aria-label='리포스트']`));
  return buttons.length ? buttons.some(b => b.querySelector(`path[d*='m-5.205-.51']`)) : null;
}, articleSel(code));
const stateOf = async (code) => {
  const t = (await snapshot(pg, { selector: articleSel(code) })).tree;
  const head = t.split('\n').slice(0, 16).join('\n');
  const follow = /button \x22팔로우\x22/.test(head) ? 'not_following' : /button \x22(팔로잉|요청됨)\x22/.test(head) ? 'following' : 'no_button';
  return { liked: t.includes('img \x22좋아요 취소\x22'), saved: t.includes('img \x22삭제\x22'), reposted: await repostState(code), follow };
};
'''

START = COMMON + r'''
await pause();
await pg.goto('https://www.instagram.com/');
await pg.locator('main article').first().waitFor({ state: 'visible', timeout: 20000 }).catch(() => null);
await pause();
const who = await activeAccount();
emit({ status: who === 'ACCOUNT' ? 'ready' : 'wrong_account', active: who, url: pg.url(), blocked: await blockedNow() });
'''

NEXT = COMMON + r'''
const skip = new Set(SKIP);
const who = await activeAccount();
if (who !== 'ACCOUNT') { emit({ status: 'wrong_account', active: who }); }
else if (!HOME.test(pg.url())) { emit({ status: 'not_home', url: pg.url(), blocked: await blockedNow() }); }
else {
  let found = null, steps = 0;
  const viewportHeight = cookieMode ? await pg.evaluate(() => window.innerHeight) : 0;
  const onScreen = async () => pg.evaluate(() => Array.from(document.querySelectorAll('main article')).flatMap(a => {
    const time = a.querySelector('a[href^=\x22/p/\x22] time, a[href^=\x22/reel/\x22] time');
    const href = time && time.closest('a').getAttribute('href');
    const m = href && href.match(/^\/(?:p|reel)\/([A-Za-z0-9_-]+)\//);
    if (!m) return [];
    return [{ code: m[1], author: a.innerText.split('\n')[0].split(' 및 ')[0].split(' • ')[0].trim(),
      recommended: Array.from(a.querySelectorAll('span')).some(s => s.textContent.trim() === '회원님을 위한 추천'),
      ad: /광고|Sponsored/.test(a.innerText.slice(0, 80)) }];
  }));
  while (!found && steps < STEPS) {
    found = (await onScreen()).find(r => !r.ad && r.author !== 'ACCOUNT' && !skip.has(r.code)) || null;
    if (found) break;
    const distance = viewportHeight
      ? Math.round(viewportHeight * (0.45 + Math.random() * 0.3))
      : 900 + Math.floor(Math.random() * 900);
    await pg.mouse.wheel(0, distance);
    await pause();
    steps++;
    if (await blockedNow()) break;
  }
  if (!found) emit({ status: 'none', steps, blocked: await blockedNow() });
  else {
    await pg.locator(articleSel(found.code)).first().scrollIntoViewIfNeeded();
    await pause();
    let lines = await articleLines(found.code);
    const more = lines.find(l => l.includes('button \x22더 보기\x22'));
    if (more) { await clickTarget(pg.locator(refAt(more))); await pause(); }
    const full = (await snapshot(pg, { selector: articleSel(found.code) })).tree.split('\n');
    const text = full.filter(l => /- text: /.test(l)).map(l => l.trim().slice(8, 600)).filter(t => t.length > 3).slice(0, 12);
    emit({ status: 'found', steps, ...found, text, state: await stateOf(found.code), blocked: await blockedNow() });
  }
}
'''

ACT = COMMON + r'''
const code = CODE;
const out = {};
if (!(await pg.locator(articleSel(code)).count())) emit({ status: 'not_in_feed' });
else {
  for (const name of ORDER) {
    await pause();
    const lines = await articleLines(code);
    const region = lines.findIndex(l => l.trim() === '- region:');
    const area = region >= 0 ? lines.slice(region) : lines;
    let ref = null;
    if (name === 'like') { const i = area.findIndex(l => l.includes('img \x22좋아요\x22')); ref = i >= 0 ? refBefore(area, i) : null;
      if (area.some(l => l.includes('img \x22좋아요 취소\x22'))) { out.like = 'already'; continue; } }
    if (name === 'save') { if (area.some(l => l.includes('img \x22삭제\x22'))) { out.save = 'already'; continue; }
      const i = area.findIndex(l => l.includes('img \x22저장\x22')); ref = i >= 0 ? refBefore(area, i) : null; }
    if (name === 'repost') { if (await repostState(code)) { out.repost = 'already'; continue; }
      ref = refAt(area.find(l => /button \x22리포스트\x22/.test(l))); }
    if (name === 'follow') { const head = lines.slice(0, 16);
      if (head.some(l => /button \x22(팔로잉|요청됨)\x22/.test(l))) { out.follow = 'already'; continue; }
      ref = refAt(head.find(l => /button \x22팔로우\x22/.test(l))); }
    if (!ref) { out[name] = 'button_not_found'; continue; }
    await clickTarget(pg.locator(ref));
    out[name] = 'clicked';
    await pause();
    if (await blockedNow()) { out.blocked = true; break; }
  }
  await pause();
  emit({ status: 'done', result: out, state: await stateOf(code), blocked: out.blocked || await blockedNow() });
}
'''

COMMENT = COMMON + r'''
const code = CODE;
const typeComment = async (box, text) => {
  if (!cookieMode) {
    await box.pressSequentially(text, { delay: 90 + Math.floor(Math.random() * 90) });
    return true;
  }
  if (await box.inputValue()) return false;
  const chars = new Intl.Segmenter('ko', { granularity: 'grapheme' }).segment(text);
  for (const { segment, index } of chars) {
    if (index) await sleep(90 + Math.floor(Math.random() * 90));
    await box.pressSequentially(segment);
  }
  return (await box.inputValue()) === text;
};
const own = async () => pg.evaluate(([c, me]) => {
  const d = document.querySelector('[role=\x22dialog\x22]') || document.querySelector('main');
  const pattern = new RegExp('^/(p|reel)/' + c + '/c/[0-9]+/$');
  const mine = (a) => { for (let el = a, k = 0; el && k < 8; el = el.parentElement, k++) {
    const ls = el.innerText.split('\n').map(l => l.trim()).filter(Boolean);
    if (ls.length > 12) return false; if (ls[0] === me) return true; } return false; };
  return [...new Set(Array.from(d.querySelectorAll('a[href]')).map(a => [a, new URL(a.href).pathname])
    .filter(([a, p]) => pattern.test(p) && mine(a)).map(([, p]) => p.replace(/^\/reel\//, '/p/')))];
}, [code, 'ACCOUNT']);
const closeDialog = async () => {
  await pause();
  const d = (await snapshot(pg, { selector: '[role=\x22dialog\x22]', interactive: true }).catch(() => null))?.tree || '';
  const close = d.split('\n').find(l => /button \x22닫기\x22|img \x22닫기\x22/.test(l));
  if (close && refAt(close)) await clickTarget(pg.locator(refAt(close))); else await pg.keyboard.press('Escape');
  await pause();
};
if (!(await pg.locator(articleSel(code)).count())) emit({ status: 'not_in_feed' });
else {
  await pause();
  const lines = await articleLines(code);
  const i = lines.findIndex(l => l.includes('img \x22댓글 달기\x22'));
  const open = i >= 0 ? refBefore(lines, i) : null;
  if (!open) emit({ status: 'button_not_found' });
  else {
    await clickTarget(pg.locator(open));
    await pg.locator('[role=\x22dialog\x22] textarea').first().waitFor({ state: 'visible', timeout: 15000 }).catch(() => null);
    await pause();
    if ((await own()).length) { emit({ status: 'already_commented' }); await closeDialog(); }
    else {
      const box = pg.locator('[role=\x22dialog\x22] textarea').first();
      if (!(await box.count())) { emit({ status: 'no_comment_box', blocked: await blockedNow() }); await closeDialog(); }
      else {
        await clickTarget(box);
        await pause();
        const typed = await typeComment(box, TEXT);
        await pause();
        if (!typed) {
          emit({ status: 'comment_text_mismatch', blocked: await blockedNow() });
          await closeDialog();
        } else {
          const form = (await snapshot(pg, { selector: '[role=\x22dialog\x22] form', interactive: true })).tree;
          const post = form.match(/button \x22게시\x22 \[ref=(\w+)\](?! \[disabled\])/);
          if (!post) { emit({ status: 'post_button_not_found' }); await closeDialog(); }
          else {
            await clickTarget(pg.locator(post[1]));
            let paths = [];
            for (let k = 0; k < 6 && !paths.length; k++) { await pause(); paths = await own(); }
            const blocked = await blockedNow();
            await closeDialog();
            emit({ status: paths.length === 1 ? 'posted' : 'not_verified', paths, blocked });
          }
        }
      }
    }
  }
}
'''

SWITCH_SCRIPT = ROOT / 'skills' / 'feed-engagement' / 'scripts' / 'engage.py'


def repl(code, account, *, cookie_mode=False):
    aside = shutil.which('aside')
    if not aside:
        raise SystemExit('aside CLI not found')
    code = code.replace('ACCOUNT', account).replace('MARK', json.dumps(MARK))
    code = f'const cookieMode = {json.dumps(cookie_mode)};\n' + code
    with tempfile.NamedTemporaryFile('w', suffix='.js', delete=False, encoding='utf-8') as f:
        f.write(code)
    try:
        done = subprocess.run([aside, 'repl', '--file', f.name], capture_output=True, encoding='utf-8',
                              errors='replace', timeout=170)
    finally:
        Path(f.name).unlink(missing_ok=True)
    for line in (done.stdout or '').split('\n'):  # Not splitlines: captions can hold U+2028.
        if line.startswith(MARK):
            return json.loads(line[len(MARK):])
    raise SystemExit('aside repl gave no result:\n' + (done.stdout or '') + (done.stderr or ''))


def feed_state(account):
    """feed-engagement's per-account record (engage.py keeps the file layout)."""
    sys.path.insert(0, str(ROOT / 'skills' / 'feed-engagement' / 'scripts'))
    import engage
    engage.use_account(account)
    return engage


def auto_comment(account, code):
    """Same once-only rules as engage.py auto-comment, but posted by clicks in the feed."""
    engage = feed_state(account)
    state = engage.load_state()
    post = state['posts'].get(code)
    if not post or post.get('status') != 'done':
        return {'status': 'not_done'}
    if post.get('commented'):
        return {'status': 'already_commented'}
    if post.get('comment_attempted'):
        return {'status': 'already_attempted'}
    post['comment_attempted'] = True
    post['word'] = engage.AUTO_COMMENT_WORD  # Keeps a failed attempt visible in `pending`.
    engage.save_state(state)
    result = repl(COMMENT.replace('TEXT', json.dumps(engage.AUTO_COMMENT_WORD, ensure_ascii=False))
                  .replace('CODE', json.dumps(code)), account)
    if result.get('status') in ('posted', 'already_commented'):
        state = engage.load_state()
        state['posts'][code]['commented'] = engage.AUTO_COMMENT_WORD
        engage.save_state(state)
    return result


def handled(account):
    """Posts this account already handled in any cookie-work round, plus ones seen this day."""
    db = ROOT / 'data' / 'cookie-work.sqlite3'
    codes = set()
    if db.exists():
        with sqlite3.connect(db) as c:
            for (post,) in c.execute('select post from posts where account=?', (account,)):
                parts = [p for p in post.split('/') if p]
                if parts:
                    codes.add(parts[-1])
    seen = SEEN / f'seen_{account}.json'
    if seen.exists():
        codes |= set(json.loads(seen.read_text('utf-8')))
    return codes


def remember(account, code):
    SEEN.mkdir(parents=True, exist_ok=True)
    seen = SEEN / f'seen_{account}.json'
    codes = json.loads(seen.read_text('utf-8')) if seen.exists() else []
    if code not in codes:
        codes.append(code)
    seen.write_text(json.dumps(codes[-500:]), 'utf-8')


UI_LINE = re.compile(r'^(회원님을 위한 추천|좋아요|댓글|더 보기|팔로우|팔로잉|원본 오디오|번역 보기|오디오|광고|'
                     r'공유|저장|리포스트|게시물|모두 보기|답글|\d)')


def is_korean(result):
    """User rule 2026-11-19: "1" (한국어 게시물만) — cookie work skips posts not written in Korean.
    Instagram UI strings are Korean, so drop UI lines, the author, hashtags, mentions and URLs before counting."""
    author = result.get('author') or ''
    body = []
    for line in result.get('text') or []:
        line = line.strip().strip('"')
        if not line or line == author or UI_LINE.match(line):
            continue
        body.append(re.sub(r'(#|@)\S+|https?://\S+', ' ', line))
    s = ' '.join(body)
    hangul = len(re.findall(r'[가-힣]', s))
    other = len(re.findall(r'[A-Za-z぀-ヿ一-鿿฀-๿Ѐ-ӿ]', s))
    return hangul >= 4 and hangul >= other * 0.5


def main():
    import random
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--account', required=True, choices=ACCOUNTS)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('start', help='Reload the home feed in the open Instagram tab and confirm the account')
    nxt = sub.add_parser('next', help='Scroll the feed to the next post not yet handled')
    nxt.add_argument('--steps', type=int, default=40)
    nxt.add_argument('--routine', choices=('cookie', 'feed'), default='cookie',
                     help='Both scan non-ad home-feed posts. Cookie mode skips non-Korean and previously seen posts; '
                          'feed mode skips posts in the feed-engagement record.')
    act = sub.add_parser('act', help='Click like/save/repost (random order), then follow, on that post in the feed')
    act.add_argument('code')
    act.add_argument('--routine', choices=('cookie', 'feed'), default='feed',
                     help='Use cookie-work clicking behavior for a cookie-work round.')
    for name in ('like', 'save', 'repost', 'follow'):
        act.add_argument('--' + name, action='store_true')
    comment = sub.add_parser('comment', help="Open the post's comment window by click, type, post, read the permalink")
    comment.add_argument('code')
    comment.add_argument('text')
    auto = sub.add_parser('auto-comment', help="Feed engagement: post the fixed word once on a post recorded as done")
    auto.add_argument('code')
    args = parser.parse_args()
    a = args.account
    if args.command == 'start':
        result = repl(START, a)
    elif args.command == 'next':
        skipped = []
        cookie_mode = args.routine == 'cookie'
        for _ in range(8):
            skip = handled(a) if cookie_mode else set(feed_state(a).load_state()['posts'])
            script = NEXT.replace('SKIP', json.dumps(sorted(skip))).replace('STEPS', str(min(args.steps, 50)))
            result = repl(script, a, cookie_mode=cookie_mode)
            if not (result.get('code') and cookie_mode):
                break
            remember(a, result['code'])
            if is_korean(result) or result.get('blocked'):
                break
            skipped.append(result['code'])
            result = {'status': 'none', 'reason': 'non_korean_only'}
        if skipped:
            result['skipped_non_korean'] = skipped
    elif args.command == 'act':
        order = [n for n in ('like', 'save', 'repost') if getattr(args, n)]
        random.shuffle(order)
        if args.follow:
            order.append('follow')
        script = ACT.replace('ORDER', json.dumps(order)).replace('CODE', json.dumps(args.code))
        result = repl(script, a, cookie_mode=args.routine == 'cookie')
    elif args.command == 'auto-comment':
        result = auto_comment(a, args.code)
    else:
        script = COMMENT.replace('TEXT', json.dumps(args.text, ensure_ascii=False)).replace('CODE', json.dumps(args.code))
        result = repl(script, a, cookie_mode=True)
    print(json.dumps(result, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    main()

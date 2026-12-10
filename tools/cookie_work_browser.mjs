/** Instagram website controls. Pass a tab claimed from the existing Chrome session. */
const ICONS = { like: '좋아요', comment: '댓글 달기', repost: '리포스트', save: '저장' };
const CHECKMARK = 'path[d*="m-5.205-.51"]';
const HANDLE = /^[a-z0-9._]{1,30}$/;
const POST = /^\/(?:p|reel)\/([A-Za-z0-9_-]+)\/$/;
const ACCOUNT_STOP = /Two Step Verification|인증 앱으로 이동|활동을 제한|활동이 제한|나중에 다시 시도|잠시 후 다시|Try again later|restrict certain activity|CAPTCHA|자동화된 활동/i;
const CLICK = { timeoutMs: 5000 };

function draw(actions) {
  const pool = [...actions];
  const selected = [];
  while (pool.length && selected.length < 3) {
    selected.push(pool.splice(Math.floor(Math.random() * pool.length), 1)[0]);
  }
  return selected;
}

export function bindCookieWork(tab, job) {
  const { account, deadline } = job;
  if (!HANDLE.test(account) || !Number.isFinite(deadline)) throw new Error('실행 계정 또는 종료 시간 오류');
  const page = tab.playwright;
  const seen = new Set();
  const profile = page.locator(`a[href="/${account}/"]:has(img[alt="${account}님의 프로필 사진"]):not(article a):not([role="dialog"] a)`);
  const post = path => {
    if (!POST.test(path)) throw new Error('홈 피드 게시물 주소 오류');
    return page.locator('article').filter({ has: page.locator(`a[href="${path}"]`) });
  };
  const icon = (path, label) => post(path).locator('section')
    .filter({ has: page.locator('svg[aria-label="공유하기"]') })
    .locator(`svg[aria-label="${label}"]`);
  const isRestricted = async () => ACCOUNT_STOP.test(await page.evaluate(() =>
    [...document.querySelectorAll('[role="alert"],[role="dialog"]')]
      .map(el => [el.getAttribute('aria-label'), el.innerText].join(' ').slice(0, 400))
      .join('\n')));
  const accountNeedsReview = async () => await isRestricted() || !await profile.first().isVisible();
  const check = async () => {
    if (Date.now() >= deadline * 1000) throw new Error('회차 종료 시각 도달');
    const url = new URL(await tab.url());
    if (url.origin !== 'https://www.instagram.com' || await accountNeedsReview()) {
      throw new Error('계정 로그인 또는 Instagram 활동 제한 확인 필요');
    }
  };

  async function home() {
    const location = new URL(await tab.url());
    if (location.origin !== 'https://www.instagram.com') throw new Error('기존 Instagram 탭을 찾을 수 없음');
    if (location.pathname !== '/') {
      const link = page.getByRole('link', { name: /^홈(?: 홈)?$/ });
      await link.click(CLICK);
    }
  }

  async function enter() {
    if (Date.now() >= deadline * 1000) throw new Error('회차 종료 시각 도달');
    await home();
    if (await page.getByRole('button', { name: '페이지 새로 고침', exact: true }).isVisible()) await tab.reload();
    if (await isRestricted()) throw new Error('Instagram 인증 또는 활동 제한 확인 필요');
    if (!await profile.first().isVisible()) {
      const saved = page.getByRole('tablist').getByRole('button', { name: account, exact: true });
      if (await saved.count() === 1) {
        await saved.click(CLICK);
      } else {
        const dialog = page.getByRole('dialog').filter({
          has: page.getByRole('heading', { name: /^(계정|프로필) 전환$/ })
        });
        if (!await dialog.isVisible()) {
          const toggle = page.getByRole('button', { name: /^(계정|프로필) 전환$/ });
          if (!await toggle.isVisible()) {
            await page.getByRole('link', { name: /^설정(?: 더 보기)?$/ }).click(CLICK);
          }
          await toggle.click(CLICK);
        }
        const option = dialog.getByRole('button').filter({
          has: page.locator(`img[alt="${account}님의 프로필 사진"]`)
        });
        try {
          await option.waitFor({ state: 'visible', timeoutMs: 5000 });
        } catch {
          throw new Error(`Chrome 전환 목록에서 정확한 @${account} 계정을 찾지 못함`);
        }
        if (await option.count() !== 1) throw new Error('전환할 계정이 하나로 확인되지 않음');
        await option.click(CLICK);
      }
      try {
        await profile.first().waitFor({ state: 'visible', timeoutMs: 9500 });
      } catch {
        if (await isRestricted()) throw new Error(`@${account}의 Instagram 인증 또는 활동 제한 확인 필요`);
        await profile.first().waitFor({ state: 'visible', timeoutMs: 6500 });
      }
    }
    await check();
    if (new URL(await tab.url()).pathname !== '/') throw new Error('Instagram 메인 피드가 아님');
  }

  async function rows() {
    return await page.evaluate(() => [...document.querySelectorAll('main article')].flatMap(article => {
      const time = article.querySelector('a[href^="/p/"] time, a[href^="/reel/"] time');
      const path = time?.closest('a')?.getAttribute('href');
      if (!path) return [];
      const text = article.innerText;
      const owner = text.split('\n')[0].split(' 및 ')[0].split(' • ')[0].trim();
      return [{ path, owner, ad: /광고|Sponsored/.test(text.slice(0, 80)) }];
    }));
  }

  async function next() {
    let stalled = 0;
    while (stalled < 3) {
      await check();
      if (new URL(await tab.url()).pathname !== '/') throw new Error('Instagram 메인 피드가 아님');
      const candidates = await rows();
      for (const row of candidates) {
        const code = POST.exec(row.path)?.[1];
        if (!code || row.ad || row.owner === account || seen.has(code)) continue;
        seen.add(code);
        const eligible = [];
        for (const [key, label] of Object.entries(ICONS)) {
          const button = icon(row.path, label);
          if (await button.count() === 1 && await button.isVisible() &&
              (key !== 'repost' || !await button.locator(CHECKMARK).count())) eligible.push(key);
        }
        if (eligible.length < 2) continue;
        const actions = draw(eligible);
        const article = post(row.path);
        const more = article.getByRole('button', { name: '더 보기', exact: true });
        if (await more.count() === 1) await more.click(CLICK);
        const caption = (await article.innerText(CLICK)).slice(-1800);
        return { ...row, actions, caption };
      }
      const feedLinks = 'a:is([href^="/p/"], [href^="/reel/"]):has(time)';
      const tail = page.locator(`main article ${feedLinks}`).last();
      if (!await tail.count()) {
        await page.locator(`main article ${feedLinks}`).first()
          .waitFor({ state: 'attached', timeoutMs: 6500 });
        continue;
      }
      const last = await tail.getAttribute('href');
      await tail.press('End', CLICK);
      try {
        await page.locator(`main article:has(a[href="${last}"]) ~ article ${feedLinks}`).first()
          .waitFor({ state: 'attached', timeoutMs: 3500 });
      } catch {
        // Instagram virtualizes the list. Check the visible tail again.
      }
      const now = await rows();
      stalled = !now.length || now.at(-1).path === last ? stalled + 1 : 0;
    }
    throw new Error('스크롤 후 피드가 새 게시물을 불러오지 않음');
  }

  const commentLinks = path => {
    const code = POST.exec(path)[1];
    return `a[href^="/p/${code}/c/"], a[href^="/reel/${code}/c/"]`;
  };

  async function ownedComment(scope, candidate, message) {
    const exact = scope.getByText(message, { exact: true });
    if (!await exact.count()) return '';
    return await exact.first().evaluate((el, args) => {
      for (let node = el, i = 0; node && i < 8; node = node.parentElement, i++) {
        const permalink = node.querySelector(args.selector);
        if (permalink && node.querySelector(`a[href="/${args.account}/"]`)) {
          return permalink.getAttribute('href').replace(/^\/reel\//, '/p/');
        }
      }
      return '';
    }, { selector: commentLinks(candidate.path), account });
  }

  async function comment(candidate, message) {
    if (!message?.trim()) throw new Error('게시물 내용에 맞는 댓글 문구가 필요함');
    await icon(candidate.path, ICONS.comment).click(CLICK);
    const dialog = page.getByRole('dialog');
    const box = dialog.getByRole('textbox', { name: '댓글 달기...' });
    await box.waitFor({ state: 'visible', timeoutMs: 6500 });
    await check();
    if (await ownedComment(dialog, candidate, message)) throw new Error('동일한 댓글이 이미 등록됨');
    await box.fill(message, CLICK);
    const send = dialog.getByRole('button', { name: '게시', exact: true });
    await check();
    if (!await send.isEnabled()) throw new Error('댓글 게시 버튼이 비활성화됨');
    await send.click(CLICK);
    let permalink;
    try {
      await dialog.getByText(message, { exact: true }).locator('xpath=../..')
        .locator(commentLinks(candidate.path)).waitFor({ state: 'attached', timeoutMs: 7500 });
      permalink = await ownedComment(dialog, candidate, message);
    } catch {
      // Re-read the actual post once without sending a second comment.
      await check();
      await tab.goto('https://www.instagram.com' + candidate.path);
      const main = page.getByRole('main');
      await main.getByRole('textbox', { name: '댓글 달기...' }).waitFor({ state: 'visible', timeoutMs: 9500 });
      await check();
      permalink = await ownedComment(main, candidate, message);
      await home();
      await check();
      if (!permalink) throw new Error('댓글을 제출했으나 등록 여부 확인 불가');
      return permalink;
    }
    if (!permalink) throw new Error('댓글 작성 계정이나 등록 상태 확인 불가');
    await page.getByRole('button', { name: '닫기', exact: true }).click(CLICK);
    return permalink;
  }

  async function perform(candidate, message) {
    const completed = [];
    let commentPath = '';
    try {
      for (const key of candidate.actions) {
        if (key === 'comment') continue;
        await check();
        const button = icon(candidate.path, ICONS[key]);
        if (await button.count() !== 1 || (key === 'repost' && await button.locator(CHECKMARK).count())) {
          throw new Error('반응 버튼이나 기존 상태가 바뀜');
        }
        await button.click(CLICK);
        const confirmation = key === 'repost' ? button.locator(CHECKMARK)
          : icon(candidate.path, key === 'like' ? '좋아요 취소' : '삭제');
        await confirmation.waitFor({ state: key === 'repost' ? 'attached' : 'visible', timeoutMs: 6000 });
        await check();
        completed.push(key);
      }
      if (candidate.actions.includes('comment')) {
        await check();
        commentPath = await comment(candidate, message);
        completed.push('comment');
      }
      return { completed, commentPath };
    } catch (error) {
      const blocked = await accountNeedsReview().catch(() => false);
      return { completed, commentPath, blocked, error: String(error.message || error).split('\n')[0] };
    }
  }

  return { enter, next, perform };
}

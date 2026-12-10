// Run via hotpost.publication_performance in the existing signed-in Aside Chrome.
async function observePublicationPerformance(usernames) {
  const origin = 'https://www.instagram.com';
  const deadline = Date.now() + 90_000;
  const snapshot = {attempted_at: new Date().toISOString(), accounts: {}};
  const loginPath = /^\/(?:accounts\/(?:login|signup)|challenge|checkpoint)(?:\/|$)/;

  async function restricted(tab) {
    return tab.evaluate(() => {
      const headings = [...document.querySelectorAll('main h1, main h2, [role="dialog"] h1')];
      return /^\/(?:accounts\/(?:login|signup)|challenge|checkpoint)(?:\/|$)/.test(location.pathname)
        || !!document.querySelector('input[name="password"]')
        || headings.some(heading =>
          /^(?:잠시 후 다시 시도|나중에 다시 시도|활동이 제한|try again later|challenge required)/i.test(heading.textContent.trim()));
    });
  }

  const existing = (await listBrowserTabs()).find(tab => {
    if (!tab.url.startsWith(origin + '/')) return false;
    const url = new URL(tab.url);
    return url.origin === origin && !loginPath.test(url.pathname);
  });
  let stopReason = existing ? null : 'browser_unavailable';
  if (existing) {
    try {
      const current = await attachBrowserTab(existing.targetId);
      if (await restricted(current)) stopReason = 'instagram_restricted';
      else if (!await current.evaluate(() => !!document.querySelector('a[href^="/direct/inbox"]'))) {
        stopReason = 'browser_unavailable';
      }
    } catch (_) {
      stopReason = 'browser_unavailable';
    }
  }

  async function readOverlay(tab, username, post) {
    const selector = `main a[href="/${username}/reel/${post.shortcode}/"]`;
    if (Date.now() >= deadline || !await tab.locator(selector).count()) return;
    try {
      await tab.locator(selector).hover({timeout: 2200});
      const observed = await tab.evaluate(path => {
        const tile = document.querySelector(path);
        const caption = [...tile.querySelectorAll('img[alt]')]
          .find(image => image.alt && image.alt !== 'Download icon')?.alt;
        const counts = [...tile.querySelectorAll('li')]
          .filter(item => item.getClientRects().length)
          .map(item => item.innerText.trim());
        return {title: (caption || '').split(/\n|\. |\? |! /)[0].trim().slice(0, 65), counts};
      }, selector);
      if (observed.title) post.title = observed.title;
      if (observed.counts.length === 2) {
        [post.likes_label, post.comments_label] = observed.counts;
      }
    } catch (_) {
      // An unavailable tile leaves its engagement metrics unobserved.
    }
  }

  for (const username of usernames) {
    const account = {observed_at: null, posts: []};
    snapshot.accounts[username] = account;
    account.failure = stopReason || (Date.now() >= deadline ? 'browser_unavailable' : 'profile_unavailable');
    if (stopReason || Date.now() >= deadline) continue;

    let reels;
    let profile;
    try {
      reels = await openTab(`${origin}/${username}/reels/`);
      if (await restricted(reels)) {
        account.failure = stopReason = 'instagram_restricted';
        continue;
      }
      await reels.locator(`main a[href^="/${username}/reel/"]`).first()
        .waitFor({state: 'visible', timeout: 5000});
      const cards = await reels.evaluate(name => {
        const result = new Map();
        for (const tile of document.querySelectorAll(`main a[href^="/${name}/reel/"]`)) {
          const shortcode = tile.pathname.split('/')[3];
          const glyph = [...tile.querySelectorAll('svg[aria-label]')]
            .find(icon => /조회수|views|plays/i.test(icon.getAttribute('aria-label')));
          const views = glyph?.parentElement?.parentElement?.innerText.trim();
          if (/^[A-Za-z0-9_-]{11}$/.test(shortcode) && !result.has(shortcode)) {
            result.set(shortcode, {shortcode, views_label: views || null});
          }
          if (result.size === 12) break;
        }
        return [...result.values()];
      }, username);
      if (!cards.some(post => post.views_label)) continue;
      for (const post of cards) await readOverlay(reels, username, post);
      account.observed_at = new Date().toISOString();
      account.posts = cards;
      delete account.failure;
      const followers = await reels.evaluate(name => {
        const link = document.querySelector(`a[href="/${name}/followers/"]`);
        if (!link) return null;
        const exact = link.querySelector('span[title]')?.getAttribute('title')?.trim();
        const shown = link.innerText.replace(/\s+/g, ' ').match(/\d[\d.,]*\s*[천만억KMB]?/i)?.[0];
        return exact || shown?.trim() || null;
      }, username).catch(() => null);
      if (typeof followers === 'string' && followers) account.followers_label = followers;
      if (await restricted(reels)) {
        stopReason = 'instagram_restricted';
        continue;
      }

      if (Date.now() < deadline && cards.some(post => !post.likes_label || !post.comments_label || !post.title)) {
        profile = await openTab(`${origin}/${username}/`);
        if (await restricted(profile)) {
          stopReason = 'instagram_restricted';
          continue;
        }
        for (const post of cards) {
          if (!post.likes_label || !post.comments_label || !post.title) await readOverlay(profile, username, post);
        }
        account.observed_at = new Date().toISOString();
      }
    } catch (_) {
      if (reels && await restricted(reels).catch(() => false)) {
        stopReason = 'instagram_restricted';
        if (!account.observed_at) account.failure = stopReason;
      }
    } finally {
      if (profile) await closeTab(profile).catch(() => {});
      if (reels) await closeTab(reels).catch(() => {});
    }
  }

  snapshot.stop_reason = stopReason;
  console.log('HOTPOST_PUBLICATION_PERFORMANCE=' + JSON.stringify(snapshot));
}

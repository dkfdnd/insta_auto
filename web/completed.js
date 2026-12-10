(function () {
  'use strict';
  const $ = selector => document.querySelector(selector);
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const date = value => value && Number.isFinite(Date.parse(value)) ? new Date(value) : null;
  const dateLabel = value => date(value)?.toLocaleDateString('ko-KR', {timeZone:'Asia/Seoul',year:'numeric',month:'long',day:'numeric'}) || '완성일 미기록';
  const monthLabel = value => date(value)?.toLocaleDateString('ko-KR', {timeZone:'Asia/Seoul',year:'numeric',month:'long'}) || '완성일 미기록';
  const observedLabel = value => date(value)?.toLocaleString('ko-KR', {
    timeZone: 'Asia/Seoul', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit'
  });
  const numbers = new Intl.NumberFormat('ko-KR');
  const metricNames = {views:'조회수', likes:'좋아요', comments:'댓글'};
  let posts = [], view = null, trigger = null;
  let accounts = [], originals = {}, activeAccount = '', activeCards = new Map(), metricsUnavailable = false;
  const modal = $('#archive-modal');
  const tabs = $('#publication-performance');
  function applyTheme(theme) {
    if (theme) document.documentElement.dataset.theme = theme;
    const dark = theme === 'dark' || (!theme && matchMedia('(prefers-color-scheme: dark)').matches);
    $('#theme-toggle').textContent = dark ? '☀️' : '🌙';
  }
  try { applyTheme(JSON.parse(localStorage.getItem('hp-theme'))); } catch (_) { applyTheme(''); }
  $('#theme-toggle').addEventListener('click', () => {
    const dark = document.documentElement.dataset.theme === 'dark' || (!document.documentElement.dataset.theme && matchMedia('(prefers-color-scheme: dark)').matches);
    const next = dark ? 'light' : 'dark';
    applyTheme(next); try { localStorage.setItem('hp-theme', JSON.stringify(next)); } catch (_) { /* Theme still works for this page. */ }
  });
  function publishedCards(account) {
    const archive = new Map(posts.map(post => [post.shortcode, post]));
    return account.uploads.map(upload => {
      const entry = archive.get(upload.reference_shortcode);
      const [base, variant] = (upload.production_shortcode || '').split('.');
      const reel = upload.metrics;
      return {
        shortcode: upload.shortcode,
        openCode: upload.can_open && entry ? upload.production_shortcode : null,
        thumbnailCode: upload.reference_shortcode,
        username: originals[base]?.username || entry?.username || '',
        title: reel?.title || entry?.title || '게시한 릴스',
        variant,
        completed_at: reel?.published_at || upload.submitted_at || entry?.completed_at,
        media: {cover: !variant || variant === 'A' ? entry?.media.cover : null, final: upload.can_open && !!entry},
        original: originals[base],
        own: reel,
        observed_at: upload.metrics_observed_at || account.observed_at,
        published: true
      };
    });
  }
  function render() {
    const account = accounts.find(item => item.username === activeAccount);
    const items = account ? publishedCards(account) : posts.map(post => ({
      ...post, openCode: post.shortcode, thumbnailCode: post.shortcode, original: originals[post.shortcode]
    }));
    const stats = $('#archive-account-status');
    $('#archive-title-label').textContent = account ? '@' + account.username : '우리가 만든 게시물';
    $('#archive-sort option[value="newest"]').textContent = account ? '최근 게시순' : '최근 완성순';
    $('#archive-sort option[value="oldest"]').textContent = account ? '오래된 게시순' : '오래된 완성순';
    stats.textContent = account
      ? (account.refresh_failed ? '최근 갱신에서 이 계정을 확인하지 못해 마지막 확인 수치를 표시합니다.'
        : account.observed_at ? `우리 릴스 수치 확인 ${observedLabel(account.observed_at)} KST` : '우리 릴스 수치는 아직 확인되지 않았어요.')
      : metricsUnavailable ? '계정별 성과를 불러오지 못했어요.' : '계정 탭에서 원본과 우리 릴스의 공개 성과를 비교할 수 있어요.';
    const query = $('#archive-query').value.trim().toLocaleLowerCase();
    const list = items.filter(post => [post.title, post.username, post.shortcode, post.thumbnailCode].join(' ').toLocaleLowerCase().includes(query))
      .sort((a,b) => {
        const left = date(a.completed_at), right = date(b.completed_at);
        if (!left || !right) return Number(!left) - Number(!right) || a.shortcode.localeCompare(b.shortcode);
        return (right - left || a.shortcode.localeCompare(b.shortcode)) * ($('#archive-sort').value === 'oldest' ? -1 : 1);
      });
    activeCards = new Map(list.filter(post => post.openCode).map(post => [post.openCode, post]));
    $('#archive-count').textContent = items.length;
    $('#archive-result').textContent = query ? `전체 ${items.length}개 중 검색 결과 ${list.length}개`
      : account ? `게시 기록 ${items.length}개 · —는 확인하지 못한 수치입니다.`
      : `완성한 게시물 ${items.length}개 · 표지를 누르면 영상과 게시물 문구를 확인할 수 있어요.`;
    $('#archive-empty').hidden = list.length > 0;
    $('#archive-empty').textContent = query ? '검색 결과가 없어요. 다른 문구나 계정으로 검색해 보세요.'
      : account ? '이 계정의 확인된 게시 기록이 없어요.' : '아직 완성한 게시물이 없어요. 제작을 마친 게시물은 여기에 쌓입니다.';
    const groups = new Map();
    for (const post of list) {
      const key = account && !post.completed_at ? '게시일 미확인' : monthLabel(post.completed_at);
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(post);
    }
    $('#archive-list').innerHTML = Array.from(groups, ([month, items]) => `<section aria-label="${esc(month)} 완성기록"><h3 class="archive-month">${esc(month)}<span>${items.length}개</span></h3><div class="archive-grid">${items.map(card).join('')}</div></section>`).join('');
    $('#archive-list').querySelectorAll('img').forEach(img => img.addEventListener('error', () => { img.hidden = true; img.nextElementSibling.hidden = false; }));
  }
  function metricPanel(label, values, time, message) {
    const stamp = observedLabel(time);
    const reactions = observedLabel(values?.engagement_observed_at);
    const timestamp = reactions && reactions !== stamp
      ? `조회 ${esc(stamp || '미확인')}<br>반응 ${esc(reactions)} KST`
      : esc(stamp ? stamp + ' KST' : message);
    return `<div class="archive-metrics-column"><h4>${label}</h4>
      <dl>${Object.entries(metricNames).map(([key, name]) => {
        const value = values?.[key];
        const labelValue = key === 'views' ? values?.views_label || values?.views_display : values?.[key + '_label'];
        return `<div><dt>${name}</dt><dd>${value == null ? '—' : esc(labelValue || numbers.format(value))}</dd></div>`;
      }).join('')}</dl><small>${timestamp}</small></div>`;
  }
  function card(post) {
    const title = post.title || `${post.username ? '@'+post.username : post.shortcode}의 완성 영상`;
    const image = post.media.cover || (post.thumbnailCode && `thumbs/${encodeURIComponent(post.thumbnailCode)}.jpg`);
    const posterTag = post.openCode ? 'button' : 'div';
    const posterAttributes = post.openCode
      ? `type="button" data-open="${esc(post.openCode)}" aria-label="${esc(title.replace(/\n/g,' '))} 영상 보기"` : '';
    const performance = post.published || post.original ? `<div class="archive-metrics">${metricPanel('원본', post.original,
      post.original?.observed_at, post.thumbnailCode ? '원본 수치 미확인' : '원본 연결 미확인')}${metricPanel(
      '우리 영상', post.own, post.own && post.observed_at,
      post.published ? '공개 수치 미확인' : '계정 탭에서 확인')}</div>` : '';
    return `<article class="archive-card" data-code="${esc(post.shortcode)}">
      <${posterTag} class="archive-poster" ${posterAttributes}>
        ${image ? `<img loading="lazy" src="${esc(image)}" alt="${esc(title.replace(/\n/g,' '))} ${post.media.cover ? '표지' : '레퍼런스 썸네일'}">` : ''}
        <span class="archive-placeholder" ${image ? 'hidden' : ''}><svg viewBox="0 0 48 48" aria-hidden="true"><rect x="7" y="5" width="34" height="38" rx="5"/><path d="m20 17 12 7-12 7z"/></svg>표지 이미지 없음</span>
        ${image && !post.media.cover ? '<span class="archive-reference-label">레퍼런스 썸네일</span>' : ''}
        ${post.media.final ? '<span class="archive-play" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="m7 4 14 8-14 8z"/></svg></span>' : ''}
      </${posterTag}><div class="archive-card-body"><div class="archive-card-meta"><span class="archive-complete">${post.published ? '게시 확인' : '제작 완료'}${post.variant ? ' · ' + ({A:'1안', B:'2안', C:'3안'}[post.variant] || '') : ''}</span><time datetime="${esc(post.completed_at || '')}">${esc(post.published && !post.completed_at ? '게시일 미확인' : dateLabel(post.completed_at))}</time></div>
      <h3>${esc(title)}</h3><p class="archive-account">${esc(post.username ? '원본 @'+post.username : post.shortcode)}</p>
      ${performance}
      ${!post.media.final && !post.published ? '<p class="archive-unavailable">이 PC의 완성 영상 파일을 확인할 수 없어요.</p>' : ''}
      ${post.openCode ? `<button class="btn ghost archive-open" type="button" data-open="${esc(post.openCode)}">${post.media.final ? '영상 · 게시물 준비' : '게시물 기록 확인'} <span aria-hidden="true">→</span></button>
        <button class="btn ghost archive-review-open" type="button" data-review="${esc(post.openCode)}">후킹·이야기 · 체크리스트</button>` : ''}</div></article>`;
  }
  function close() {
    if (modal.hidden) return;
    view?.close(); view = null;
    modal.querySelectorAll('video,audio').forEach(player => player.pause());
    $('#archive-detail').textContent = '';
    modal.hidden = true; document.body.style.overflow = '';
    trigger?.focus();
  }
  $('#archive-list').addEventListener('click', event => {
    const button = event.target.closest('[data-open], [data-review]'); if (!button) return;
    const reviewing = Boolean(button.dataset.review);
    const post = activeCards.get(button.dataset.review || button.dataset.open); if (!post) return;
    trigger = button; view?.close();
    modal.hidden = false; document.body.style.overflow = 'hidden';
    const dialog = modal.querySelector('.modal-card');
    dialog.classList.toggle('video-review-dialog', reviewing);
    dialog.scrollTop = 0;
    $('#archive-dialog-title').textContent = reviewing ? '후킹·이야기와 체크리스트' : '완성 영상 · 게시물 준비';
    view = reviewing ? window.HotpostVideoReview.mount($('#archive-detail'), post)
      : window.PostPreparation.mount($('#archive-detail'), {...post, shortcode: post.openCode});
    modal.querySelector('[data-close][aria-label]').focus();
  });
  modal.addEventListener('click', event => { if (event.target.closest('[data-close]')) close(); });
  document.addEventListener('keydown', event => {
    if (modal.hidden) return;
    if (event.key === 'Escape') { event.preventDefault(); close(); }
    if (event.key !== 'Tab') return;
    const items = Array.from(modal.querySelectorAll('button:not(:disabled),a[href],input:not(:disabled),select:not(:disabled),textarea:not(:disabled),video[controls],summary,[tabindex="0"]')).filter(el => el.getClientRects().length);
    const first = items[0], last = items[items.length-1];
    if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
    else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
  });
  function activateTab(button) {
    activeAccount = button.dataset.account;
    tabs.querySelectorAll('[role="tab"]').forEach(tab => {
      tab.setAttribute('aria-selected', String(tab === button));
      tab.tabIndex = tab === button ? 0 : -1;
    });
    $('#archive-list').setAttribute('aria-labelledby', button.id);
    render();
  }
  tabs.addEventListener('click', event => {
    const button = event.target.closest('[role="tab"]');
    if (button) activateTab(button);
  });
  tabs.addEventListener('keydown', event => {
    const buttons = [...tabs.querySelectorAll('[role="tab"]')];
    const current = buttons.indexOf(event.target);
    const indexes = {Home: 0, End: buttons.length - 1,
      ArrowLeft: (current + buttons.length - 1) % buttons.length,
      ArrowRight: (current + 1) % buttons.length};
    if (current === -1 || !(event.key in indexes)) return;
    event.preventDefault();
    const button = buttons[indexes[event.key]];
    button.focus();
    activateTab(button);
  });
  async function load() {
    $('#archive-retry').hidden = true; $('#archive-empty').hidden = true;
    $('#archive-result').textContent = '완성기록을 불러오는 중…';
    try {
      const response = await fetch('/api/completed-posts?performance=1', {cache:'no-store'});
      if (!response.ok) throw new Error();
      const result = await response.json(); if (!Array.isArray(result.posts)) throw new Error();
      posts = result.posts;
      accounts = result.performance?.accounts || [];
      originals = result.performance?.originals || {};
      metricsUnavailable = result.performance === null;
      tabs.querySelectorAll('[data-account]:not([data-account=""])').forEach(tab => tab.remove());
      for (const [index, account] of accounts.entries()) {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'btn ghost';
        button.id = `archive-tab-account-${index}`;
        button.dataset.account = account.username;
        button.setAttribute('role', 'tab');
        button.setAttribute('aria-controls', 'archive-list');
        button.textContent = '@' + account.username;
        tabs.append(button);
      }
      activateTab([...tabs.querySelectorAll('[role="tab"]')].find(tab => tab.dataset.account === activeAccount)
        || $('#archive-tab-all'));
    } catch (_) { $('#archive-result').textContent = '완성기록을 불러오지 못했어요. 서버 연결을 확인하고 다시 시도해 주세요.'; $('#archive-retry').hidden = false; }
  }
  $('#archive-query').addEventListener('input', render);
  $('#archive-sort').addEventListener('change', render);
  $('#archive-retry').addEventListener('click', load);
  $('#archive-query').value = new URLSearchParams(window.location?.search).get('q') || '';
  load();
})();

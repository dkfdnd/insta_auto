(function () {
  'use strict';
  // 데이터는 모두 textContent 로 넣는다(innerHTML 금지).
  const $ = id => document.getElementById(id);
  const EDITIONS = {A: '1안', B: '2안', C: '3안'};
  const REASONS = {
    no_share_time: '공유 시각 기록이 없어 연결하지 못했어요.',
    no_candidate: '공유 시각에 맞는 우리 릴스를 아직 못 찾았어요.',
    ambiguous: '공유 시각에 맞는 릴스가 여러 개라 연결을 보류했어요.',
    title_mismatch: '시각은 맞지만 릴스 제목이 게시 문구와 달라 연결하지 않았어요.'
  };
  const MINIMUM = 5;
  const DAY = 86400000;
  const numbers = new Intl.NumberFormat('ko-KR');
  const parse = value => value && Number.isFinite(Date.parse(value)) ? new Date(value) : null;
  const when = value => parse(value)?.toLocaleString('ko-KR', {
    timeZone: 'Asia/Seoul', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit'
  }) || '미확인';
  const day = value => parse(value)?.toLocaleDateString('ko-KR', {
    timeZone: 'Asia/Seoul', year: 'numeric', month: 'numeric', day: 'numeric'
  }) || '미확인';
  const count = value => typeof value === 'number' ? numbers.format(value) : '미측정';
  const index = value => typeof value === 'number' ? value.toFixed(2) : '미측정';
  const edition = value => EDITIONS[value] || '—';
  function median(values) {
    const sorted = values.slice().sort((a, b) => a - b);
    const middle = Math.floor(sorted.length / 2);
    return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
  }
  function element(tag, text, className) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text != null) node.textContent = text;
    return node;
  }
  function row(cells) {
    const tr = document.createElement('tr');
    for (const cell of cells) tr.append(element('td', cell));
    return tr;
  }
  function stat(label, value, flagged) {
    const line = element('div', null, 'stat');
    line.append(element('span', label), element('span', value, flagged ? 'flag' : ''));
    return line;
  }

  function renderTrust(workspaces) {
    const list = $('trust-times');
    list.textContent = '';
    for (const item of workspaces) {
      const times = (item.summary?.accounts || []).map(account => account.observed_at).filter(parse).sort();
      list.append(element('li', `${item.label}: 마지막 성과 확인 ${item.summary
        ? (times.length ? when(times[times.length - 1]) + ' KST' : '아직 없음') : '읽지 못함'}`));
    }
  }

  function renderPeople(workspaces, generated) {
    const box = $('person-cards');
    box.textContent = '';
    const since = (parse(generated) || new Date()).getTime() - 28 * DAY;
    for (const item of workspaces) {
      const card = element('section', null, 'card');
      card.append(element('h3', item.label));
      if (!item.summary) {
        card.append(element('p', item.error || '기록을 읽지 못했어요.', 'flag'));
        box.append(card);
        continue;
      }
      const {accounts, uploads} = item.summary;
      for (const account of accounts) {
        card.append(stat('@' + account.username, account.followers == null ? '팔로워 미확인' : '팔로워 ' + count(account.followers)));
      }
      if (!accounts.length) card.append(element('p', '게시 계정이 아직 없어요.', 'muted'));
      const recent = uploads.filter(upload => (parse(upload.published_at)?.getTime() || 0) >= since).length;
      const d7 = uploads.map(upload => upload.checkpoints?.d7?.views).filter(value => typeof value === 'number');
      const indexes = uploads.map(upload => upload.index_d7).filter(value => typeof value === 'number');
      card.append(stat('최근 28일 게시', recent + '편'));
      card.append(stat('7일 조회수 중앙값', d7.length < MINIMUM ? `표본 부족 — 판단 금지 (${d7.length}편)`
        : `${count(median(d7))} (${d7.length}편)`, d7.length < MINIMUM));
      card.append(stat('평소 대비 지수 중앙값', indexes.length < MINIMUM ? `표본 부족 — 판단 금지 (${indexes.length}편)`
        : `${index(median(indexes))} (${indexes.length}편)`, indexes.length < MINIMUM));
      box.append(card);
    }
  }

  const EMPTY_JOURNAL = '아직 기록된 변형이 없어요';
  const OVERLAP = '변경 2개 겹침 — 원인 구분 불가';
  const journal = item => Array.isArray(item.summary?.journal) ? item.summary.journal : [];
  function times(value) {
    if (typeof value !== 'number') return '—';
    return value.toFixed(2) + '배';
  }
  function judged(score) {
    if (score.verdict !== '유력' || typeof score.ratio !== 'number' || score.ratio === 1) return score.verdict;
    return `${score.verdict} (직전보다 ${score.ratio > 1 ? '높음' : '낮음'})`;
  }
  function table(headers) {
    const wrap = element('div', null, 'table-wrap');
    const grid = document.createElement('table');
    const head = document.createElement('thead');
    const top = document.createElement('tr');
    for (const header of headers) top.append(element('th', header));
    head.append(top);
    const body = document.createElement('tbody');
    grid.append(head, body);
    wrap.append(grid);
    return {wrap, body};
  }

  // 변형 성적표: 같은 계정·같은 영역에서 변형 그룹과 직전 그룹(직전 변형 또는 기준)의 7일 조회수 중앙값 비교.
  function renderVariations(workspaces) {
    const section = $('variation-report');
    section.textContent = '';
    if (!workspaces.some(item => journal(item).length)) {
      section.append(element('p', EMPTY_JOURNAL, 'empty'));
      return;
    }
    for (const item of workspaces) {
      section.append(element('h3', item.label));
      if (!journal(item).length) {
        section.append(element('p', item.summary ? EMPTY_JOURNAL : (item.error || '기록을 읽지 못했어요.'), 'empty'));
        continue;
      }
      const {wrap, body} = table(['계정', '변형', '영역', '시작일', '편수', '7일 값 확보', '직전 대비', '판정']);
      for (const entry of journal(item)) {
        const scores = Object.entries(entry.accounts || {});
        const name = `${entry.id} ${entry.title || ''}`.trim() + (entry.ended_at ? ` (끝남 ${day(entry.ended_at)})` : '');
        if (!scores.length) body.append(row(['—', name, entry.area_label || entry.area, day(entry.started_at), '0편', '0편', '—', '—']));
        for (const [account, score] of scores) {
          const tr = row(['@' + account, name, entry.area_label || entry.area, day(entry.started_at),
            score.n_published + '편', score.n_d7 + '편', times(score.ratio), judged(score)]);
          if (score.n_d7 < MINIMUM) tr.lastChild.className = 'flag';
          body.append(tr);
        }
      }
      section.append(wrap);
    }
  }

  function side(value) {
    return `${value.label} @${value.account} · ${day(value.published_at)} · 7일 ${count(value.d7_views)} · 지수 ${index(value.index_d7)}`;
  }

  function renderHeadToHead(result) {
    const labels = Object.fromEntries(result.workspaces.map(item => [item.id, item.label]));
    const body = $('h2h-rows');
    body.textContent = '';
    for (const match of result.head_to_head) {
      body.append(row([match.reference_shortcode, edition(match.edition), side(match.left), side(match.right),
        match.winner ? labels[match.winner] + ' 승' : '무판정', match.notes.join(' / ') || '—']));
    }
    if (!result.head_to_head.length) {
      const tr = row(['아직 같은 원본·같은 편 맞대결이 없어요.']);
      tr.firstChild.colSpan = 6;
      body.append(tr);
    }
    $('h2h-record').textContent = (result.records || []).filter(record => record.decided).map(record => {
      const left = labels[record.left], right = labels[record.right];
      return `${left} 대 ${right}: 판정 ${record.decided}번 중 ${left} ${record.left_wins}승 — ${record.verdict}`
        + (record.verdict === '유력' && record.leader ? ` (${labels[record.leader]} 쪽)` : '');
    }).join(' · ') || '판정할 수 있는 맞대결이 아직 없어요.';
  }

  function variantCell(upload) {
    const cell = document.createElement('td');
    if (!upload.variants) {
      cell.textContent = '—';
      return cell;
    }
    const ids = Object.values(upload.variants).filter(value => typeof value === 'string' && value);
    cell.textContent = ids.length ? ids.join(' · ') : '기준';
    if (upload.overlap) cell.append(element('div', OVERLAP, 'flag'));
    return cell;
  }

  function renderUploads(workspaces) {
    const body = $('upload-rows');
    body.textContent = '';
    const columns = 8;
    const uploads = workspaces.flatMap(item => (item.summary?.uploads || []).map(upload => ({...upload, label: item.label})));
    const starts = workspaces.flatMap(item => journal(item).map(entry => ({entry, label: item.label})));
    const at = value => parse(value)?.getTime() || 0;
    // 새 것이 위: 변형 시작 구분 행은 그 시각 뒤에 게시된 영상들 바로 아래에 온다.
    const events = [...uploads.map(upload => ({time: at(upload.published_at), upload})),
      ...starts.map(start => ({time: at(start.entry.started_at), start}))]
      .sort((a, b) => b.time - a.time || (a.upload ? -1 : 1));
    for (const event of events) {
      if (event.start) {
        const {entry, label} = event.start;
        const tr = row([`── ${entry.area_label || entry.area} ${entry.id} 시작: ${entry.title || ''} ──`
          + (workspaces.length > 1 ? ` (${label})` : '')]);
        tr.className = 'divider';
        tr.firstChild.colSpan = columns;
        body.append(tr);
        continue;
      }
      const upload = event.upload;
      const tr = row([upload.label, '@' + upload.account, edition(upload.edition), day(upload.published_at),
        count(upload.checkpoints?.d3?.views), count(upload.checkpoints?.d7?.views),
        typeof upload.index_d7 === 'number' ? index(upload.index_d7) : (upload.index_note || '미측정')]);
      tr.append(variantCell(upload));
      body.append(tr);
    }
    if (!uploads.length) {
      const tr = row(['아직 확인된 게시가 없어요.']);
      tr.firstChild.colSpan = columns;
      body.append(tr);
    }
  }

  function renderAttention(workspaces) {
    const list = $('attention');
    list.textContent = '';
    for (const item of workspaces) {
      if (item.error) list.append(element('li', `${item.label}: ${item.error}`));
      for (const entry of item.summary?.unlinked || []) {
        list.append(element('li', `${item.label} @${entry.account} ${entry.production_shortcode} (${edition(
          entry.production_shortcode.split('.')[1])}, 공유 ${when(entry.share_attempted_at)}): ${REASONS[entry.reason] || '연결하지 못했어요.'}`));
      }
      for (const warning of item.summary?.warnings || []) list.append(element('li', `${item.label}: ${warning}`));
    }
    if (!list.children.length) list.append(element('li', '지금 확인할 것이 없어요.'));
  }

  async function load() {
    try {
      const response = await fetch('/api/comparison', {cache: 'no-store'});
      const result = await response.json();
      if (!response.ok || !Array.isArray(result.workspaces)) throw new Error(result.error || '');
      renderTrust(result.workspaces);
      renderPeople(result.workspaces, result.generated_at);
      renderVariations(result.workspaces);
      renderHeadToHead(result);
      renderUploads(result.workspaces);
      renderAttention(result.workspaces);
      $('compare-status').textContent = `${when(result.generated_at)} KST 기준`;
    } catch (error) {
      $('compare-status').textContent = error.message || '성과를 불러오지 못했어요. 입구 서버가 켜져 있는지 확인해 주세요.';
    }
  }
  load();
})();

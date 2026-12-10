(() => {
  'use strict';

  const stages = window.HotpostWorkflowRules;
  const {escape: esc, entries, group} = window.HotpostWorkflowChecklist;
  const tabs = document.getElementById('review-stages');
  const query = document.getElementById('review-query');
  const panel = document.getElementById('review-panel');
  const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
  const checked = new Set();
  const normalized = text => String(text).normalize('NFKC').toLocaleLowerCase().replace(/\s+/g, '');
  const hashStage = () => stages.find(stage => stage.id === location.hash.slice(1)
    || stage.groups.some(([, , sectionId]) => sectionId && sectionId === location.hash.slice(1))) || null;
  let active = hashStage();
  let diagramTimer;
  let stepIndex = 0;

  const byStage = new Map(stages.map(stage => [stage.id, entries(stage)]));
  const storyBeats = [
    ['작은 식탁 끝에서 손님 자리가 나왔어요!', '평소의 작은 식탁과 가장자리에서 상판이 움직이는 단서를 함께 보여줍니다. 자리가 어디서 생기는지 궁금하게 만듭니다.'],
    ['큰 접시 하나 올리면 물컵도 모서리에 겨우 걸쳐 놨거든요.', '모서리에 놓인 물컵으로 공간이 얼마나 부족했는지 보여줍니다. 첫 문장에서 상황이 충분히 들렸으면 이 문장은 줄입니다.'],
    ['상판을 펼치니까 큰 접시 옆에도 반찬 그릇 놓을 자리가 생겼어요.', '손으로 펼치는 동작과 같은 구도의 전후 화면이 답입니다. 핵심 이득은 음식의 종류보다 그릇을 놓을 공간입니다.'],
    ['친구가 오늘은 접시 좀 밀어 달라는 말 안 해도 되겠다며 웃더라구요.', '공간이 넓어진 실용적 이득이 둘이 편하게 식사하는 기분으로 이어집니다. 등장한 사람이 바뀐 점을 알아차립니다.'],
    ['댓글에 나도 남겨주세요.', '시연과 반응까지 끝낸 뒤 한 번만 요청합니다. 이 문장을 빼도 식탁을 알아보고 싶은 이유가 남는지 확인합니다.'],
  ];

  function count(rules) {
    return rules.filter(rule => checked.has(rule.id)).length;
  }

  function updateProgress() {
    const overview = tabs.querySelector('[data-stage="overview"]');
    if (!active && !query.value.trim()) overview.setAttribute('aria-current', 'step');
    else overview.removeAttribute('aria-current');
    for (const stage of stages) {
      const rules = byStage.get(stage.id);
      const button = tabs.querySelector('[data-stage="' + stage.id + '"]');
      button.querySelector('.stage-count').textContent = `${count(rules)}/${rules.length} 검토`;
      if (stage === active && !query.value.trim()) button.setAttribute('aria-current', 'step');
      else button.removeAttribute('aria-current');
    }
    const progress = panel.querySelector('.review-progress');
    if (progress) {
      const rules = byStage.get(active.id);
      const done = count(rules);
      progress.querySelector('strong').textContent = `${done} / ${rules.length}`;
      progress.querySelector('progress').value = done;
      panel.querySelector('[data-reset]').disabled = !checked.size;
    }
  }

  function diagram(stage) {
    const [phase, title, detail] = stage.diagram[0];
    return `<section class="review-diagram" aria-label="${esc(stage.name)} 흐름">
      <div class="diagram-bar">
        <h3>${stage.id === 'script' ? '릴스 한 편의 이야기 구조' : '단계 흐름'}</h3>
        <button class="diagram-play" type="button" data-play>${reducedMotion.matches ? '다음 단계' : '▶ 흐름 재생'}</button>
      </div>
      <div class="diagram-track">
        ${stage.diagram.map(([phase, name], index) =>
          `<button type="button" data-step="${index}" aria-pressed="${index === 0}"><span>${esc(phase)}</span><b>${esc(name)}</b></button>`).join('')}
      </div>
      <div class="diagram-note" role="status"><span>${esc(phase)} · ${esc(title)}</span><p>${esc(detail)}</p></div>
      ${stage.id === 'script' ? `<div class="story-beat"><h4>확장형 식탁으로 보는 집필 예시</h4><p data-beat-line>${esc(storyBeats[0][0])}</p><small data-beat-reason>${esc(storyBeats[0][1])}</small></div>` : ''}
      ${stage.parallel ? `<div class="parallel-lane"><strong>${esc(stage.parallel[0])}</strong><span>${esc(stage.parallel[1])}</span><span>${esc(stage.parallel[2])}</span></div>` : ''}
    </section>`;
  }

  function editions(stage) {
    if (!stage.editions) return '';
    return `<section class="review-editions" aria-label="편별 제작 기준">
      ${stage.editions.map(([edition, actor, length, approach]) =>
        `<article><h3>${esc(edition)}<span>${esc(actor)}</span></h3><p>${esc(length)}</p><small>${esc(approach)}</small></article>`).join('')}
    </section>`;
  }

  const groupMarkup = (title, rules, sectionId) => group(title, rules, rule => checked.has(rule.id), undefined, sectionId);

  function render() {
    stopPlayback();
    stepIndex = 0;
    const search = query.value.trim();
    if (search) {
      const keywords = search.split(/\s+/).map(normalized);
      const matches = stages.map(stage => ({
        stage,
        rules: byStage.get(stage.id).filter(rule => {
          const haystack = normalized([stage.name, rule.group, rule.title, rule.instruction, rule.evidence, rule.detail].join(' '));
          return keywords.every(word => haystack.includes(word));
        }),
      })).filter(result => result.rules.length);
      const total = matches.reduce((sum, result) => sum + result.rules.length, 0);
      panel.innerHTML = `<div class="review-stage-head"><div><h2 id="stage-title">검색 결과 ${total}개</h2><p>모든 제작 단계의 규칙을 검색합니다.</p></div></div>
        ${total ? matches.map(result => groupMarkup(result.stage.name, result.rules)).join('')
          : '<div class="empty">일치하는 규칙이 없습니다. 짧은 단어로 다시 찾아보세요.</div>'}`;
      updateProgress();
      return;
    }
    if (!active) {
      panel.replaceChildren(document.getElementById('workflow-overview').content.cloneNode(true));
      updateProgress();
      return;
    }

    const rules = byStage.get(active.id);
    panel.innerHTML = `
      <div class="review-stage-head">
        <div><h2 id="stage-title">${esc(active.title)}</h2><p>${esc(active.outcome)}</p></div>
        <div class="review-progress">
          <div><span>이 단계 검토</span> <strong>0 / ${rules.length}</strong></div>
          <progress aria-label="이 단계 검토 항목" max="${rules.length}" value="0"></progress>
          <div class="progress-footer"><small>체크는 열린 탭에서 유지</small><button type="button" data-show-rules>체크리스트 ↓</button></div>
        </div>
      </div>
      ${diagram(active)}
      ${editions(active)}
      <div class="review-rules-head" tabindex="-1">
        <div><h3>제작 기준과 확인 방법</h3><p>${esc(active.sources)}</p></div>
        <button class="btn ghost" type="button" data-reset>전체 체크 지우기</button>
      </div>
      ${active.groups.map(([title, , sectionId]) => groupMarkup(title, rules.filter(rule => rule.group === title), sectionId)).join('')}
      ${active.id === 'daily' || active.id === 'publish' ? '<a class="btn ghost performance-link" href="completed.html#publication-performance">릴스 완성기록 · 계정별 성과 보기 →</a>' : ''}`;
    if (active.id === 'script') {
      panel.querySelector('.review-rules-head').before(document.getElementById('workflow-story').content.cloneNode(true));
    }
    updateProgress();
  }

  function selectStep(index) {
    stepIndex = index;
    const [phase, title, detail] = active.diagram[index];
    panel.querySelectorAll('[data-step]').forEach(button => {
      button.setAttribute('aria-pressed', String(Number(button.dataset.step) === index));
    });
    const note = panel.querySelector('.diagram-note');
    note.querySelector('span').textContent = phase + ' · ' + title;
    note.querySelector('p').textContent = detail;
    if (active.id === 'script') {
      const [line, reason] = storyBeats[index];
      panel.querySelector('[data-beat-line]').textContent = line;
      panel.querySelector('[data-beat-reason]').textContent = reason;
    }
  }

  function stopPlayback() {
    clearTimeout(diagramTimer);
    diagramTimer = undefined;
    const play = panel.querySelector('[data-play]');
    if (play) play.textContent = reducedMotion.matches ? '다음 단계' : '▶ 흐름 재생';
  }

  function advance() {
    diagramTimer = setTimeout(() => {
      if (stepIndex === active.diagram.length - 1) {
        stopPlayback();
        return;
      }
      selectStep(stepIndex + 1);
      advance();
    }, 5500);
  }

  tabs.innerHTML = '<button type="button" data-stage="overview"><span class="stage-cue">처음 방문했다면</span><b>전체 흐름</b></button>' + stages.map(stage => `<button type="button" data-stage="${stage.id}">
    <span class="stage-cue">${esc(stage.cue)}</span><b>${esc(stage.name)}</b><span class="stage-count"></span></button>`).join('');

  function scrollToSection() {
    const section = document.getElementById(location.hash.slice(1));
    if (section && panel.contains(section)) section.scrollIntoView();
    return section && panel.contains(section) ? section : panel;
  }

  function chooseStage(id, focus = false, sectionId = id) {
    active = stages.find(stage => stage.id === id) || null;
    query.value = '';
    if (location.hash !== '#' + sectionId) history.pushState(null, '', '#' + sectionId);
    render();
    const section = scrollToSection();
    if (section === panel && (focus || panel.getBoundingClientRect().top < tabs.getBoundingClientRect().bottom)) panel.scrollIntoView();
    if (focus) {
      const heading = section.querySelector(section === panel ? '#stage-title' : 'h3');
      heading.tabIndex = -1;
      heading.focus({preventScroll: true});
    }
  }

  tabs.addEventListener('click', event => {
    const button = event.target.closest('[data-stage]');
    if (button) chooseStage(button.dataset.stage);
  });
  window.addEventListener('hashchange', () => {
    active = hashStage();
    query.value = '';
    render();
    scrollToSection();
  });
  query.addEventListener('input', render);
  panel.addEventListener('change', event => {
    const input = event.target.closest('[data-rule-check]');
    if (!input) return;
    if (input.checked) checked.add(input.dataset.ruleCheck);
    else checked.delete(input.dataset.ruleCheck);
    updateProgress();
  });
  panel.addEventListener('click', event => {
    const target = event.target.closest('button');
    if (!target) return;
    if (target.dataset.stage) chooseStage(target.dataset.stage, true, target.dataset.section || target.dataset.stage);
    if ('showRules' in target.dataset) {
      const checklist = panel.querySelector('.review-rules-head');
      checklist.focus({preventScroll: true});
      checklist.scrollIntoView();
    }
    if ('reset' in target.dataset) {
      checked.clear();
      panel.querySelectorAll('[data-rule-check]').forEach(input => { input.checked = false; });
      updateProgress();
    }
    if ('step' in target.dataset) {
      stopPlayback();
      selectStep(Number(target.dataset.step));
    }
    if ('play' in target.dataset) {
      if (reducedMotion.matches) selectStep((stepIndex + 1) % active.diagram.length);
      else if (diagramTimer) stopPlayback();
      else {
        selectStep(0);
        target.textContent = 'Ⅱ 재생 멈추기';
        advance();
      }
    }
  });
  reducedMotion.addEventListener('change', stopPlayback);
  window.HotpostDisplay.theme(document.getElementById('theme-toggle'));
  render();
  scrollToSection();
})();

(function () {
  'use strict';

  const stages = window.HotpostWorkflowRules;
  const {escape: esc, entries, group} = window.HotpostWorkflowChecklist;
  const editionNames = {A: '1안', B: '2안', C: '3안'};
  const editionName = id => editionNames[id.split('.')[1]] || '';
  const stageRules = new Map(stages.map(stage => [stage.id, entries(stage)]));
  const rules = [...stageRules.values()].flat();
  const storyRules = {
    opening: ['후킹', '첫 문장과 첫 장면을 하나의 후킹으로'],
    hook_setup: ['후킹의 전제', '시청자의 질문에서 시연을 거쳐 답으로'],
    setup: ['상황 설정', '다섯 역할을 자연스럽게 연결'],
    demonstration: ['제품 시연', '시청자의 질문에서 시연을 거쳐 답으로'],
    result: ['생활의 변화', '무엇이 어떻게 좋아졌는지 말하기'],
    hook_payoff: ['후킹의 답', '시청자의 질문에서 시연을 거쳐 답으로'],
    empathy: ['공감·반응', '실용과 감정의 공감을 둘 다 확인'],
    cta: ['마지막 댓글 요청', '마지막은 “나도” 한 줄'],
    middle_cta: ['본문 중간 댓글 요청', '마지막은 “나도” 한 줄'],
    caption: ['대본·자막 연결', '선택 원고와 최종 음성의 시간축', 'audio'],
  };

  const timeLabel = start => start.toFixed(2).replace(/0+$/, '').replace(/\.$/, '') + '초';

  function timestamp(start, label, target = 'final', frame = '') {
    if (!Number.isFinite(start)) return '';
    const when = timeLabel(start);
    return `<button type="button" data-jump="${start}" data-target="${target}"${frame ? ` data-frame="${esc(frame)}"` : ''} aria-pressed="false" aria-label="${esc(when + ' · ' + label + ' 보기')}">${when} <span aria-hidden="true">${frame ? '▧' : '▶'}</span></button>`;
  }

  function comparisonMarkup(review) {
    const {reference, story} = review;
    const markers = reference?.markers || [];
    const adaptation = reference?.adaptation || {};
    const first = story?.lines?.[0];
    const demoLine = story?.lines?.find(line => line.roles.includes('demonstration') && line.scenes.length);
    const demo = adaptation.demo || demoLine?.scenes[demoLine.focus_scene];
    const original = markers.map(mark => `<li>${timestamp(mark.start, '원본 ' + mark.kind, 'reference', mark.frame)}
      <div><strong>${esc(mark.kind)}</strong>${mark.quote ? `<q>${esc(mark.quote)}</q>` : ''}<p>${esc(mark.text)}</p></div></li>`).join('');
    const kept = adaptation.kept || story?.source_facts;
    const changed = adaptation.changed || [story?.story?.genre, story?.story?.people_and_direction].filter(Boolean).join(' · ') || story?.change_note;
    const reason = adaptation.reason || story?.reason;
    return `<section class="story-comparison" aria-label="원본과 우리 영상 비교">
      <div class="story-compare-heading"><h4>원본에서 가져온 것과 바꾼 것</h4>
        ${story?.lines?.length ? '<button type="button" data-story-timeline>문장별 타임라인 ↓</button>' : ''}</div>
      <div class="story-compare-grid">
        <article><h5>원본의 시작</h5>
          ${reference?.analysis ? `<p>${esc(reference.analysis)}</p>` : ''}
          ${original ? `<ul>${original}</ul>` : reference?.media
            ? `<ul><li>${timestamp(0, '원본 처음', 'reference')}<span>원본 처음 보기</span></li></ul>`
            : '<p>보관된 원본 파일이 없어 원본 릴스에서 시작 장면을 확인할 수 있어요.</p>'}</article>
        <article><h5>우리 ${esc(editionName(review.review_id) || '완성본')}</h5>
          ${first ? `<ul><li>${timestamp(first.start, '우리 첫 문장')}<div><strong>첫 문장</strong><q>${esc(first.text)}</q></div></li>
            ${demo ? `<li>${timestamp(demo.start, '우리 시연')}<div><strong>시연</strong><p>${esc(demo.text)}</p></div></li>` : ''}</ul>`
            : review.media.final ? `<ul><li>${timestamp(0, '우리 영상 처음')}<span>완성본 처음 보기</span></li></ul>` : ''}
          ${kept ? `<p><strong>${adaptation.kept ? '이어받은 점' : '원본과 대조한 제품 사실'}</strong> ${esc(kept)}</p>` : ''}
          ${changed ? `<p><strong>바꾼 전개</strong> ${esc(changed)}</p>` : ''}
          ${reason ? `<p><strong>그렇게 바꾼 이유</strong> ${esc(reason)}</p>`
            : story?.qa_note ? '<p>아래에 제작 당시 검토 메모가 있어요.</p>' : '<p>이 편의 후킹 선택 이유는 기록에서 확인되지 않았어요.</p>'}</article>
      </div></section>`;
  }

  function storyMarkup(review) {
    const {story} = review;
    const comparison = comparisonMarkup(review);
    if (!story?.lines?.length) return comparison + '<p class="story-unavailable">이 완성본에 연결된 이야기·자막 타임라인 기록을 확인할 수 없어요.</p>';
    const facts = [['장르', story.story?.genre], ['인물과 관계', story.story?.people_and_direction], ['감정 변화', story.story?.emotion_curve]];
    const hasTimes = story.lines.some(line => Number.isFinite(line.start));
    const lines = story.lines.map(line => {
      const chips = line.roles.filter(role => storyRules[role]).map(role => {
        const [label, rule, stage = 'script'] = storyRules[role];
        return `<button type="button" data-story-rule="${esc(stage + ':' + rule)}" aria-label="${esc(label + ' · 규칙: ' + rule)}">${esc(label)} <span aria-hidden="true">↗</span></button>`;
      }).join('');
      const main = line.scenes[line.focus_scene];
      const others = line.scenes.filter((_, index) => index !== line.focus_scene);
      const cuts = others.map(scene => `<li>${timestamp(scene.start, '이 장면')}<span>${esc(scene.text)}</span></li>`).join('');
      const quote = Number.isFinite(line.start)
        ? `<button type="button" class="story-quote-button" data-jump="${line.start}" aria-pressed="false">
             <span class="story-quote-time">${timeLabel(line.start)} <span aria-hidden="true">▶</span></span><span>${esc(line.text)}</span></button>`
        : `<small>시각 미확인</small><blockquote>${esc(line.text)}</blockquote>`;
      return `<li class="story-line">
        ${quote}<div class="story-line-meta">${chips}</div>
        ${line.note ? `<p class="story-line-note">${esc(line.note)}</p>` : ''}
        ${main ? `<div class="story-scene">${timestamp(main.start, '이 장면')}<p>${esc(main.text)}</p></div>` : ''}
        ${cuts ? `<details><summary>함께 나온 다른 장면 ${others.length}개</summary><ul>${cuts}</ul></details>` : ''}
      </li>`;
    }).join('');
    return `${comparison}<section class="story-intent">
      <h4>이야기 구성 ${story.effect ? `<span>${esc(story.effect)}</span>` : ''}</h4>
      ${facts.some(([, value]) => value) ? `<dl>${facts.filter(([, value]) => value).map(([key, value]) => `<div><dt>${key}</dt><dd>${esc(value)}</dd></div>`).join('')}</dl>` : ''}
      ${story.weakness || story.qa_note ? `<details${story.reason ? '' : ' open'}><summary>제작 당시 검토 메모</summary>${[story.weakness, story.qa_note].filter(Boolean).map(note => `<p>${esc(note)}</p>`).join('')}</details>` : ''}
    </section>
    <h4 class="story-timeline-title" tabindex="-1">실제 대본과 완성본 장면</h4>
    <p class="story-usage">${hasTimes ? '문장 시각은 자막 시작, 장면 시각은 편집 컷 시작 기준입니다.' : '대본은 확인했습니다. 이 영상의 문장별 시각은 확인할 수 없어요.'} 시각을 눌러 재생 위치를 옮기고, 역할을 눌러 연결된 규칙을 확인할 수 있습니다.</p>
    <ol class="story-lines">${lines}</ol>`;
  }

  function mount(root, post) {
    let controller, review;
    let active = stages.find(stage => stage.id === 'script');
    const checked = new Set();

    root.innerHTML = `<section class="video-review" aria-label="영상별 후킹과 워크플로우 검토">
      <header class="video-review-header"><h3>${esc(post.title || '완성 영상')}</h3>
        <div data-review-editions></div><span data-review-count aria-live="polite"></span>
      </header>
      <div class="video-review-body">
        <div class="video-review-evidence" aria-label="원본, 완성본과 대본" data-review-evidence>
          <div class="video-review-players"><section data-reference-player></section><section data-final-player></section></div>
          <details class="video-review-script"><summary>제작 대본 전체 보기</summary><div tabindex="0"></div></details>
        </div>
        <div class="video-review-workspace">
          <nav class="video-review-modes" aria-label="영상 검토 화면">
            <button class="btn ghost" type="button" data-review-mode="story" aria-pressed="true">후킹·이야기</button>
            <button class="btn ghost" type="button" data-review-mode="rules" aria-pressed="false">체크리스트</button>
          </nav>
          <div class="video-review-story" aria-label="후킹 선택과 실제 전개"></div>
          <div class="video-review-checklist" aria-label="제작 규칙" hidden>
            <nav aria-label="검토 단계">${stages.map(stage => `<button class="btn ghost" type="button" data-review-stage="${stage.id}">${esc(stage.name)}<span></span></button>`).join('')}</nav>
            <p role="status" data-review-status></p><div data-review-rules></div>
          </div>
        </div>
      </div></section>`;

    const evidence = root.querySelector('[data-review-evidence]');
    const referencePlayer = evidence.querySelector('[data-reference-player]');
    const finalPlayer = evidence.querySelector('[data-final-player]');
    const scriptText = evidence.querySelector('.video-review-script div');
    const heading = root.querySelector('.video-review-header h3');
    const editionPicker = root.querySelector('[data-review-editions]');
    const modeButtons = [...root.querySelectorAll('[data-review-mode]')];
    const storyPanel = root.querySelector('.video-review-story');
    const checklist = root.querySelector('.video-review-checklist');
    const ruleList = root.querySelector('[data-review-rules]');
    const status = root.querySelector('[data-review-status]');
    const progress = root.querySelector('[data-review-count]');
    const stageButtons = [...root.querySelectorAll('[data-review-stage]')];

    // Keep distinct rule keys so marking separate rules in different windows cannot overwrite them.
    const storageKey = id => `hotpost:video-review:${review.review_id}:${id}`;

    function show(mode) {
      storyPanel.hidden = mode !== 'story';
      checklist.hidden = mode !== 'rules';
      for (const button of modeButtons) {
        button.setAttribute('aria-pressed', String(button.dataset.reviewMode === mode));
      }
    }

    function updateProgress() {
      progress.textContent = review ? `${checked.size} / ${rules.length} 반영 확인` : '';
      for (const button of stageButtons) {
        const items = stageRules.get(button.dataset.reviewStage);
        button.disabled = !review;
        button.querySelector('span').textContent = review ? `${items.filter(rule => checked.has(rule.id)).length}/${items.length}` : '';
        button.setAttribute('aria-pressed', String(button.dataset.reviewStage === active.id));
      }
    }

    function renderStage() {
      const items = stageRules.get(active.id);
      ruleList.innerHTML = active.groups.map(([title]) => group(title, items.filter(rule => rule.group === title),
        rule => checked.has(rule.id), '반영 확인')).join('');
      updateProgress();
    }

    function pause() { evidence.querySelectorAll('video').forEach(player => player.pause()); }

    async function load(code, focusEdition = false) {
      controller?.abort();
      const request = new AbortController();
      controller = request;
      pause();
      review = null;
      checked.clear();
      ruleList.textContent = '';
      storyPanel.textContent = '후킹과 이야기 기록을 불러오는 중…';
      finalPlayer.textContent = '';
      scriptText.textContent = '';
      editionPicker.textContent = '';
      status.textContent = '대본과 완성본을 불러오는 중…';
      updateProgress();
      try {
        const response = await fetch(`/api/post-preparations/${encodeURIComponent(code)}?review=1`,
          {cache: 'no-store', signal: request.signal});
        if (!response.ok) throw new Error('Review unavailable');
        const result = await response.json();
        if (request.signal.aborted) return;
        if (!result.review_id || !Array.isArray(result.editions) || !result.media) throw new Error('Incomplete review');
        review = result;
      } catch (_) {
        if (!request.signal.aborted) {
          status.textContent = '영상 검토 자료를 불러오지 못했어요.';
          const retry = document.createElement('button');
          retry.className = 'btn ghost';
          retry.textContent = '다시 불러오기';
          retry.addEventListener('click', () => load(code, focusEdition));
          show('story');
          storyPanel.replaceChildren(document.createTextNode('영상 검토 자료를 불러오지 못했어요. '), retry);
          retry.focus({preventScroll: true});
        }
        return;
      }

      const name = editionName(review.review_id);
      heading.textContent = review.title || post.title || '완성 영상';
      if (review.editions.length > 1) {
        editionPicker.innerHTML = `<div class="video-review-edition-tabs" role="group" aria-label="비교할 제작안">${review.editions.map(id =>
          `<button type="button" class="btn ghost" data-edition="${esc(id)}" aria-pressed="${id === review.review_id}">${esc(editionName(id))}</button>`).join('')}</div>`;
        if (focusEdition) editionPicker.querySelector('[aria-pressed="true"]').focus({preventScroll: true});
      } else {
        editionPicker.textContent = name;
      }
      const {final, cover} = review.media;
      if (!referencePlayer.innerHTML) {
        const reference = review.reference;
        const frame = reference?.markers?.find(marker => marker.frame);
        referencePlayer.innerHTML = `<h4>원본</h4>${reference?.media
          ? `<video controls playsinline preload="metadata" data-review-player="reference" src="${esc(reference.media)}" aria-label="원본 재생"></video>`
          : frame ? `<img data-reference-frame src="${esc(frame.frame)}" alt="${esc(frame.text)}">
                     <p class="reference-frame-status" data-reference-frame-time aria-live="polite">원본 장면 캡처 · ${timeLabel(frame.start)}</p>`
          : `${reference?.embed ? `<iframe src="${esc(reference.embed)}" title="원본 Instagram 릴스" loading="lazy" allowfullscreen></iframe>` : ''}
             ${reference?.url ? `<a class="btn ghost" href="${esc(reference.url)}" target="_blank" rel="noopener noreferrer">원본 릴스 열기 ↗</a>` : '<p>원본 재생 파일을 확인할 수 없어요.</p>'}`}`;
      }
      finalPlayer.innerHTML = `<h4>우리 ${esc(name || '완성본')}</h4>${final
        ? `<video controls playsinline preload="metadata" data-review-player="final" src="${esc(final)}"${cover ? ` poster="${esc(cover)}"` : ''} aria-label="완성본 재생"></video>`
        : '<p>보관된 완성 영상 파일을 확인할 수 없어요.</p>'}`;
      scriptText.innerHTML = `<p>${esc(review.script || '이 완성본과 연결된 제작 대본을 확인할 수 없어요.')}</p>`;
      storyPanel.innerHTML = storyMarkup(review);
      storyPanel.scrollTop = 0;
      status.textContent = '체크는 이 브라우저에 영상별로 저장됩니다.';
      try {
        for (const rule of rules) {
          if (localStorage.getItem(storageKey(rule.id)) === '1') checked.add(rule.id);
        }
      } catch (_) {
        status.textContent = '이 브라우저에서 저장된 체크를 읽을 수 없어요.';
      }
      renderStage();
    }

    root.querySelector('.video-review-modes').addEventListener('click', event => {
      const button = event.target.closest('[data-review-mode]');
      if (button) show(button.dataset.reviewMode);
    });

    editionPicker.addEventListener('click', event => {
      const button = event.target.closest('[data-edition]');
      if (button && button.dataset.edition !== review?.review_id) load(button.dataset.edition, true);
    });

    storyPanel.addEventListener('click', event => {
      const button = event.target.closest('button');
      if (!button) return;
      if ('storyTimeline' in button.dataset) {
        const timeline = storyPanel.querySelector('.story-timeline-title');
        timeline.focus({preventScroll: true});
        timeline.scrollIntoView({block: 'start'});
      }
      if ('jump' in button.dataset) {
        const target = button.dataset.target === 'reference' ? 'reference' : 'final';
        const player = evidence.querySelector(`[data-review-player="${target}"]`);
        if (button.dataset.frame && target === 'reference') {
          const still = referencePlayer.querySelector('[data-reference-frame]');
          still.src = button.dataset.frame;
          still.alt = button.closest('li').querySelector('p').textContent;
          referencePlayer.querySelector('[data-reference-frame-time]').textContent =
            '원본 장면 캡처 · ' + timeLabel(Number(button.dataset.jump));
        } else if (player) {
          // Exact frame edges can seek to the preceding frame after MP4 timebase rounding.
          player.currentTime = Number(button.dataset.jump) + 0.001;
        } else return;
        for (const jump of storyPanel.querySelectorAll('[data-jump][aria-pressed="true"]')) {
          if ((jump.dataset.target || 'final') === target) jump.setAttribute('aria-pressed', 'false');
        }
        button.setAttribute('aria-pressed', 'true');
      }
      if (button.dataset.storyRule) {
        const id = button.dataset.storyRule;
        active = stages.find(stage => id.startsWith(stage.id + ':'));
        show('rules');
        renderStage();
        const input = [...ruleList.querySelectorAll('[data-rule-check]')].find(item => item.dataset.ruleCheck === id);
        input?.closest('.review-rule').scrollIntoView({block: 'nearest'});
        input?.focus({preventScroll: true});
      }
    });

    checklist.querySelector('nav').addEventListener('click', event => {
      const button = event.target.closest('[data-review-stage]');
      if (!button || !review) return;
      active = stages.find(stage => stage.id === button.dataset.reviewStage);
      renderStage();
      ruleList.scrollTop = 0;
    });

    ruleList.addEventListener('change', event => {
      const input = event.target.closest('[data-rule-check]');
      if (!input || !review) return;
      const id = input.dataset.ruleCheck;
      try {
        if (input.checked) {
          localStorage.setItem(storageKey(id), '1');
          checked.add(id);
        } else {
          localStorage.removeItem(storageKey(id));
          checked.delete(id);
        }
        status.textContent = '이 브라우저에 저장했습니다.';
      } catch (_) {
        input.checked = checked.has(id);
        status.textContent = '체크를 저장하지 못했어요. 브라우저 저장 설정을 확인해 주세요.';
      }
      updateProgress();
    });

    load(post.openCode);
    return {close() { controller?.abort(); }};
  }

  window.HotpostVideoReview = {mount};
})();

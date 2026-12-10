(async function () {
  'use strict';
  const list = document.getElementById('carousel-cards');
  const status = document.getElementById('carousel-status');
  window.HotpostDisplay.theme(document.getElementById('theme-toggle'));

  function label(tag, text, className) {
    const element = document.createElement(tag);
    element.textContent = text;
    if (className) element.className = className;
    return element;
  }

  try {
    const response = await fetch('/api/carousel-candidates', {cache: 'no-store'});
    if (!response.ok) throw new Error('candidate report unavailable');
    const {candidates} = await response.json();
    for (const candidate of candidates) {
      const card = document.createElement('li');
      card.className = 'card carousel-card';
      const counts = [
        candidate.likes === null ? '좋아요 수치 미표시' : `좋아요 ${candidate.likes.toLocaleString('ko-KR')}`,
        candidate.comments === null ? '댓글 수치 미표시' : `댓글 ${candidate.comments.toLocaleString('ko-KR')}`,
      ];
      card.append(
        label('h2', candidate.title),
        label('p', `@${candidate.account} · ${candidate.published}`, 'hint'),
        label('p', counts.join(' · '), 'carousel-counts'),
        label('p', candidate.idea, 'carousel-idea'),
      );
      if (candidate.source_url) {
        const link = label('a', '원본 게시물 보기 ↗', 'btn ghost');
        link.href = candidate.source_url;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        card.append(link);
      } else {
        card.append(label('p', '원본 링크 외부 접속 미확인', 'hint'));
      }
      list.append(card);
    }
    status.textContent = candidates.length ? `캐러셀 후보 ${candidates.length}개` : '등록된 캐러셀 후보가 없습니다.';
  } catch (error) {
    status.textContent = '캐러셀 후보 목록을 불러오지 못했어요.';
  }
})();

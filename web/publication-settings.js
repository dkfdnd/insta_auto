(async function () {
  'use strict';
  const form = document.querySelector('#publication-settings');
  const period = form.elements.period;
  const save = form.querySelector('button[type="submit"]');
  const status = document.querySelector('#settings-status');
  window.HotpostDisplay.theme(document.querySelector('#theme-toggle'));

  form.addEventListener('submit', async event => {
    event.preventDefault();
    period.disabled = save.disabled = true;
    status.textContent = '저장하는 중…';
    try {
      await window.HotpostDisplay.savePublicationPeriod(Number(period.value));
      status.textContent = '게시 시각 범위를 저장했습니다.';
    } catch (error) {
      status.textContent = error.message;
    } finally {
      period.disabled = save.disabled = false;
    }
  });

  try {
    const settings = await window.HotpostDisplay.load();
    if (window.HOTPOST_SHARED_READ_ONLY) {
      if (settings.publication_period !== undefined) period.value = settings.publication_period;
      status.textContent = '공유 화면 · 게시 시각 범위는 설치한 PC에서 변경할 수 있어요.';
      return;
    }
    if (settings.publication_period === undefined) {
      status.textContent = '이 PC의 로컬 화면에서 설정을 변경할 수 있습니다.';
      return;
    }
    period.value = settings.publication_period;
    period.disabled = save.disabled = false;
    status.textContent = '';
  } catch (error) {
    status.textContent = error.message;
  }
})();

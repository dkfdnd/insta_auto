"""Settings UI against an isolated publication server; no service login or publishing."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import threading
import time

import pytest

from hotpost.config import Settings
from hotpost.daily_ranking import MODE, PUBLISHED_RUN_NOTE
from hotpost.installation_settings import read, save
from hotpost.publication_server import PublicationServer, make_publication_handler
from hotpost.storage import Storage


@contextmanager
def settings_page(tmp_path, width=1280):
    pw = pytest.importorskip('playwright.sync_api')
    settings = Settings(data_dir=tmp_path/'data', influencer_file=tmp_path/'accounts.txt',
                        web_dir=Path(__file__).resolve().parents[1]/'web')
    save(settings.data_dir, {'revision': 0, 'values': {
        'publication_accounts': ['first.brand', 'second.brand'], 'discovery_account': 'reader',
        'storefront_url': 'https://influencers.coupang.com/s/test', 'collection': 'Test',
        'littly_logins': {'first.brand': {'provider': 'google', 'account_hint': 'first@example.test'},
                          'second.brand': {'provider': 'chrome', 'account_hint': 'second@example.test'}}}})
    server = PublicationServer(('127.0.0.1', 0), make_publication_handler(settings))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with pw.sync_playwright() as p:
            browser = p.chromium.launch(channel='chrome', headless=True)
            page = browser.new_page(viewport={'width': width, 'height': 950}, color_scheme='light')
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(f'http://127.0.0.1:{server.server_port}/setup.html')
            pw.expect(page.locator('#account-count')).to_have_text('2개')
            page.locator('[data-target="accounts"]').click()
            yield page, settings, pw.expect
            assert errors == []
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(3)


def capture(page, name):
    folder = os.environ.get('HOTPOST_UI_REVIEW_DIR')
    if folder:
        Path(folder).mkdir(parents=True, exist_ok=True)
        page.evaluate('window.scrollTo(0, 0)')
        page.screenshot(path=str(Path(folder)/name), full_page=True)


def test_settings_register_delete_and_direct_route_persist_through_real_api(tmp_path, monkeypatch):
    writes = []
    monkeypatch.setattr('hotpost.installation_http.store_credential', lambda *args: writes.append(args))
    with settings_page(tmp_path) as (page, settings, expect):
        expect(page.locator('[data-account="first.brand"] select')).to_have_value('google')
        page.locator('#publication-account').fill('@NEW.brand')
        page.locator('#publication-account').press('Enter')
        row = page.locator('[data-account="new.brand"]')
        page.locator('[data-target="connections"]').click()
        expect(row.locator('select')).to_have_value('email')
        row.get_by_label('@new.brand 리틀리 이메일').fill('saved@example.test')
        row.get_by_label('리틀리 비밀번호', exact=True).fill('fixture-password')
        page.get_by_role('button', name='연결 정보 저장', exact=True).click()
        expect(page.locator('#setup-save-status')).to_contain_text('저장 완료')
        stored = read(settings.data_dir)['values']
        assert stored['publication_accounts'] == ['first.brand', 'second.brand', 'new.brand']
        assert stored['littly_logins']['new.brand'] == {
            'provider': 'email', 'account_hint': 'saved@example.test'}
        assert writes == [('new.brand', 'saved@example.test', 'fixture-password')]
        page.reload()
        expect(page.locator('#account-count')).to_have_text('3개')
        expect(row.get_by_label('@new.brand 리틀리 이메일')).to_have_value('saved@example.test')
        expect(row.get_by_label('리틀리 비밀번호', exact=True)).to_have_value('')
        row.locator('select').select_option('kakao')
        expect(row.locator('input[type="password"]')).to_be_hidden()
        row.get_by_label('@new.brand Chrome에 저장된 카카오 계정').fill('saved Kakao')
        capture(page, 'settings-desktop.png')
        page.get_by_role('button', name='@second.brand 등록 삭제', exact=True).click()
        expect(page.locator('#setup-done')).to_be_hidden()
        page.get_by_role('button', name='연결 정보 저장', exact=True).click()
        expect(page.locator('#setup-save-status')).to_contain_text('저장 완료')
        stored = read(settings.data_dir)['values']
        assert stored['publication_accounts'] == ['first.brand', 'new.brand']
        assert 'second.brand' not in stored['littly_logins']
        assert stored['littly_logins']['first.brand']['provider'] == 'google'
        assert stored['littly_logins']['new.brand'] == {'provider': 'kakao', 'account_hint': 'saved Kakao'}
        assert len(writes) == 1


def test_settings_mobile_handles_duplicate_and_pending_input_without_overflow(tmp_path):
    with settings_page(tmp_path, width=390) as (page, settings, expect):
        page.locator('#publication-account').fill('@FIRST.brand')
        page.get_by_role('button', name='등록', exact=True).click()
        expect(page.locator('#account-add-status')).to_contain_text('이미 등록')
        page.locator('#publication-account').fill('pending')
        page.locator('[data-target="connections"]').click()
        page.get_by_role('button', name='연결 정보 저장', exact=True).click()
        expect(page.locator('#account-add-status')).to_contain_text('등록 버튼을 먼저')
        assert read(settings.data_dir)['revision'] == 1
        page.locator('#publication-account').fill('')
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        assert page.get_by_role('button', name='등록', exact=True).bounding_box()['height'] >= 44
        capture(page, 'settings-mobile.png')


def test_publication_settings_filters_dashboard_and_keeps_account_setup_separate(tmp_path):
    with settings_page(tmp_path) as (page, settings, expect):
        end = int(time.time())

        def post(code, age, rank, eligible=True):
            return dict(shortcode=code, username='creator', taken_at=end-age*3600, kind='reel',
                        caption='', hashtags=[], ranking_mode=MODE, eligible=eligible, rank=rank,
                        rank_score=4-rank, views=200_000, tier=1, multiplier=4-rank,
                        ratios={}, evaluated_at=end-48*3600)

        current = dict(ranking_mode=MODE, collection_started_at=end, generated_at=end,
                       criteria={'version': 1, 'values': {'minViews': 100_000, 't1': 1.8}},
                       settings={'recent_days': 3}, summary={'accounts': 1}, accounts=[],
                       posts=[post('recent', 23, 1), post('three-days', 60, 2)])
        settings.report_path.write_text(json.dumps(current), 'utf8')
        archive = settings.data_dir / 'collected.json'
        earlier = settings.data_dir / 'earlier.json'
        archived_at = end - 48*3600
        archive.write_text(json.dumps({**current, 'collection_started_at': archived_at, 'posts': [
            post('historical', 100, 3), post('too-old', 170, 3), post('three-days', 60, 2),
            post('no-longer-eligible', 95, 2, False),
        ]}), 'utf8')
        earlier.write_text(json.dumps({**current, 'collection_started_at': archived_at-3600,
                                       'posts': [post('no-longer-eligible', 95, 2)]}), 'utf8')
        store = Storage(settings.db_path)
        try:
            for started, path in [(archived_at-3600, earlier), (archived_at, archive)]:
                store.record_run(started, 'browser_ui_existing_chrome', 1, 0, 1, PUBLISHED_RUN_NOTE + str(path))
        finally:
            store.close()

        page.get_by_role('link', name='터진 게시물', exact=True).click()
        expect(page.locator('#result-count')).to_have_text('2')
        for hours, count in [('24', '1'), ('168', '3'), ('72', '2')]:
            page.get_by_role('link', name='설정', exact=True).click()
            period = page.get_by_role('combobox', name='게시 시각', exact=True)
            expect(period).to_be_enabled()
            period.select_option(hours)
            page.get_by_role('button', name='설정 저장').click()
            expect(page.locator('#settings-status')).to_contain_text('저장했습니다')
            page.reload()
            expect(period).to_have_value(hours)
            page.get_by_role('link', name='터진 게시물로 돌아가기').click()
            expect(page.locator('#result-count')).to_have_text(count)
            if hours == '168':
                expect(page.locator('[data-code="historical"].card')).to_contain_text('이전 수집')
                expect(page.locator('[data-code="no-longer-eligible"].card')).to_have_count(0)
                expect(page.locator('[data-code="too-old"].card')).to_have_count(0)

        page.get_by_role('link', name='내 계정 연결', exact=True).click()
        expect(page.get_by_role('heading', name='내 계정과 연결 관리')).to_be_visible()

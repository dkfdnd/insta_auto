"""Publication drafts and reference accounts, independent of retired Studio."""
import argparse
from datetime import datetime, timezone
import email.utils
from functools import partial
import html
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import re
import sqlite3
from urllib.parse import parse_qs, urlparse

from . import display_settings

from .account_registry_http import AccountRegistryHTTP
from .accounts import AccountRegistry
from .config import load_settings
from .post_preparation import PostPreparation
from .post_preparation_http import PostPreparationHTTP
from .installation_http import InstallationHTTP
from .publication_performance import read_publication_performance
from .archive_performance import read_archive_performance
from .storage import Storage


def read_carousel_candidates(data_dir):
    try:
        report = json.loads((data_dir / 'carousel-candidates.json').read_text('utf8'))
    except FileNotFoundError:
        return {'candidates': []}
    if not isinstance(report, dict) or not isinstance(report.get('candidates'), list):
        raise ValueError('Invalid carousel candidates')
    candidates = []
    for row in report['candidates']:
        fields = ('shortcode', 'account', 'title', 'published', 'idea')
        if not isinstance(row, dict) or any(not isinstance(row.get(field), str) for field in fields):
            continue
        if not re.fullmatch(r'[A-Za-z0-9_-]{11}', row['shortcode']):
            continue
        item = {field: row[field] for field in fields}
        for field in ('likes', 'comments'):
            count = row.get(field)
            item[field] = count if type(count) is int and count >= 0 else None
        source = row.get('verified_source_url')
        if isinstance(source, str) and re.fullmatch(r'https://[a-z0-9-]+\.trycloudflare\.com/[^\s]*', source):
            item['source_url'] = source
        candidates.append(item)
    return {'candidates': candidates}


def workroom_band(label, data_dir_name):
    """A small fixed strip so a second person's server is never mistaken for the original."""
    text = html.escape(f'{label} · 작업실 기록은 {data_dir_name}')
    return ('<div data-hotpost-workroom="" style="position:fixed;top:0;left:50%;transform:translateX(-50%);'
            'z-index:2147483647;padding:2px 12px;border-radius:0 0 8px 8px;background:#b45309;color:#fff;'
            'font:600 12px/1.6 system-ui,sans-serif;white-space:nowrap;pointer-events:none">'
            + text + '</div>').encode('utf8')


def with_workroom_band(page, band):
    match = re.search(rb'<body\b[^>]*>', page, re.I)
    at = match.end() if match else len(page)
    return page[:at] + band + page[at:]


def make_publication_handler(settings, snapshot=None, review_dir=None):
    accounts = AccountRegistry(settings)
    service = PostPreparation(settings)
    snapshot = dict(snapshot or {})
    band = workroom_band(settings.workroom_label, settings.data_dir.name) if settings.workroom_label else None

    class Handler(InstallationHTTP, AccountRegistryHTTP, PostPreparationHTTP, SimpleHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'

        def log_message(self, *args):
            pass

        def _body(self, body, kind='application/json; charset=utf-8', status=200):
            self.send_response(status)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            if self.command != 'HEAD':
                self.wfile.write(body)

        def _json(self, value, status=200):
            self._body(json.dumps(value, ensure_ascii=False).encode('utf8'), status=status)

        def send_head(self):
            page = self._workroom_page() if band else None
            if page is None:
                return super().send_head()
            try:
                f = open(page, 'rb')
            except OSError:
                return super().send_head()
            with f:
                mtime = os.fstat(f.fileno()).st_mtime
                if self._not_modified(mtime):
                    self.send_response(304)
                    self.end_headers()
                    return None
                body = with_workroom_band(f.read(), band)
            self.send_response(200)
            self.send_header('Content-type', 'text/html')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Last-Modified', self.date_time_string(mtime))
            self.end_headers()
            return io.BytesIO(body)

        def _workroom_page(self):
            """The static HTML file the base handler would serve with 200, else None."""
            path = self.translate_path(self.path)
            if os.path.isdir(path):
                if not urlparse(self.path).path.endswith('/'):
                    return None  # base handler redirects
                path = next((os.path.join(path, name) for name in ('index.html', 'index.htm')
                             if os.path.isfile(os.path.join(path, name))), None)
                if path is None:
                    return None  # directory listing stays as before
            if path.endswith('/') or not os.path.isfile(path) or self.guess_type(path) != 'text/html':
                return None
            return path

        def _not_modified(self, mtime):
            # Same rule as SimpleHTTPRequestHandler.send_head.
            if 'If-Modified-Since' not in self.headers or 'If-None-Match' in self.headers:
                return False
            try:
                since = email.utils.parsedate_to_datetime(self.headers['If-Modified-Since'])
            except (TypeError, IndexError, OverflowError, ValueError):
                return False
            if since.tzinfo is None:
                since = since.replace(tzinfo=timezone.utc)
            if since.tzinfo is not timezone.utc:
                return False
            return datetime.fromtimestamp(mtime, timezone.utc).replace(microsecond=0) <= since

        def do_GET(self):
            if self.installation_request(settings):
                return
            target = urlparse(self.path)
            path = target.path
            if path == '/settings.html':
                self.path = '/publication-settings.html'
            if path == '/':
                from .installation_settings import read
                if not read(settings.data_dir)['configured']:
                    self.send_response(302)
                    self.send_header('Location','/setup.html')
                    self.send_header('Content-Length','0')
                    self.end_headers()
                    return
            if self.account_registry_request(accounts):
                return
            if self.post_preparation_request(service, head=self.command == 'HEAD'):
                return
            if path == '/api/health':
                self._json({'mode': 'publication', 'production_workers': 0, 'collection_workers': 0,
                            'reference_accounts': True})
            elif path == '/api/workroom':
                # Name only; never the absolute data path.
                self._json({'label': settings.workroom_label, 'data_dir_name': settings.data_dir.name})
            elif path == '/api/completed-posts':
                completed = {'posts': service.completed()}
                if parse_qs(target.query).get('performance') == ['1']:
                    try:
                        completed['performance'] = read_archive_performance(settings)
                    except Exception:  # 성과 부분이 어떤 이유로 실패해도 완성 목록은 그대로 보여 준다
                        completed['performance'] = None
                self._json(completed)
            elif path == '/api/publication-performance':
                try:
                    self._json(read_publication_performance(settings.data_dir))
                except (OSError, ValueError):
                    self._json({'error': '게시 성과를 불러오지 못했어요.'}, 503)
            elif path == '/api/carousel-candidates':
                try:
                    self._json(read_carousel_candidates(settings.data_dir))
                except (OSError, ValueError):
                    self._json({'error': '캐러셀 후보 목록을 불러오지 못했어요.'}, 503)
            elif path == '/api/display-settings':
                store = Storage(settings.db_path)
                try:
                    values = display_settings.read(store)
                    if self.installation_can_save():
                        values['publication_period'] = display_settings.read_publication_period(store)
                    self._json({'values': values, 'defaults': display_settings.DEFAULTS})
                finally:
                    store.close()
            elif path in ('/data.js', '/api/report'):
                report = json.loads(settings.report_path.read_text('utf8')) if settings.report_path.is_file() else {
                    'ranking_mode':'views_per_follower_72h','is_sample':False,'source':'browser_ui_existing_chrome',
                    'generated_at':0,'generated_at_kst':'첫 수집 전','settings':{'recent_days':3},
                    'criteria':{'version':1,'values':{'t1':settings.acquisition_min_views_per_follower,
                    't2':settings.tier2_multiplier,'t3':settings.tier3_multiplier,'minViews':settings.acquisition_min_views}},
                    'accounts':[],'posts':[],'topics':[],'summary':{'accounts':0,'posts':0,'hot':0,'reels':0}}
                if report.get('ranking_mode') == 'views_per_follower_72h':
                    from .reference_registry import load
                    from .daily_ranking import archived_posts, public_production
                    registry = load(settings.data_dir / 'reference-status.json')
                    if (path == '/api/report' and parse_qs(target.query).get('history') == ['7d']
                            and self.installation_can_save()):
                        report['history_posts'] = archived_posts(settings, report, 168)
                    for post in report['posts'] + report.get('history_posts', []):
                        production = registry['posts'].get(post['shortcode'], {}).get('production', {})
                        post['production'] = public_production(post['shortcode'], production)
                if path == '/api/report':
                    self._json(report)
                else:
                    self._body(('window.HOTPOST_REPORT = '+json.dumps(report, ensure_ascii=False)+';').encode('utf8'),
                               'application/javascript; charset=utf-8')
            elif review_dir and path in ('/ui-review/post-thumbnail-update.jpg', '/ui-review/yellow-mask-12.5.jpg',
                                         '/ui-review/post-preparation-content.jpg', '/ui-review/post-preparation.jpg'):
                self._body((Path(review_dir)/Path(path).name).read_bytes(), 'image/jpeg')
            elif self.path in snapshot:
                self._json(snapshot[self.path])
            elif path.startswith('/api/'):
                self._json({'error': '게시물 준비와 레퍼런스 계정 관리만 연결되어 있습니다.'}, 404)
            elif self.command == 'HEAD':
                super().do_HEAD()
            else:
                super().do_GET()

        def do_HEAD(self):
            self.do_GET()

        def do_POST(self):
            if self.account_registry_request(accounts):
                return
            if urlparse(self.path).path.endswith('/coupang-link'):
                if self.post_preparation_request(service, coupang=True):
                    return
            if self.post_preparation_request(service, thumbnail=True):
                return
            self._blocked()

        def do_PUT(self):
            if urlparse(self.path).path == '/api/publication-period':
                self.save_publication_period()
                return
            if self.installation_request(settings):
                return
            if self.account_registry_request(accounts):
                return
            if self.post_preparation_request(service, write=True):
                return
            self._blocked()

        def save_publication_period(self):
            self.close_connection = True
            origin = urlparse(self.headers.get('Origin', ''))
            if (not self.installation_can_save() or origin.scheme != 'http'
                    or origin.netloc != self.headers.get('Host')):
                self._json({'error': '게시 시각 범위는 이 PC의 로컬 화면에서 저장해 주세요.'}, 403)
                return
            try:
                size = int(self.headers.get('Content-Length', '0'))
                if not 0 < size <= 1024:
                    raise ValueError('설정 입력 크기를 확인하세요.')
                payload = json.loads(self.rfile.read(size))
                if not isinstance(payload, dict) or set(payload) != {'period'}:
                    raise ValueError('게시 시각 범위를 확인하세요.')
                store = Storage(settings.db_path)
                try:
                    display_settings.save_publication_period(store, payload['period'])
                finally:
                    store.close()
                self._json({'period': payload['period']})
            except ValueError as error:
                self._json({'error': str(error)}, 400)

        def do_DELETE(self):
            if not self.account_registry_request(accounts):
                self._blocked()

        def _blocked(self):
            self.close_connection = True
            self._json({'error': '제작·수집은 중지되어 있습니다. 게시물 준비와 계정 관리만 가능합니다.'}, 405)

        do_PATCH = _blocked

    return partial(Handler, directory=str(settings.web_dir))


class PublicationServer(ThreadingHTTPServer):
    request_queue_size = 128
    daemon_threads = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8776)
    parser.add_argument('--snapshot', type=Path)
    parser.add_argument('--review-dir', type=Path)
    args = parser.parse_args()
    snapshot = json.loads(args.snapshot.read_text('utf8')) if args.snapshot else {}
    handler = make_publication_handler(load_settings(), snapshot, args.review_dir)
    server = PublicationServer((args.host, args.port), handler)
    print(f'Publication dashboard on {args.port}; production/collection workers=0', flush=True)
    server.serve_forever()


if __name__ == '__main__':
    main()

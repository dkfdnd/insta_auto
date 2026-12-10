"""Workroom strip on the publication server; without a workroom every response stays byte-identical."""
from contextlib import closing, contextmanager
from email.utils import formatdate
from http.client import HTTPConnection
import json
import threading

import pytest

from hotpost.config import Settings
from hotpost.publication_server import PublicationServer, make_publication_handler

PAGE = b'<!doctype html><html><head><title>t</title></head><body class="x">\xec\x95\x88\xeb\x85\x95</body></html>'


@contextmanager
def server(tmp_path, label):
    web = tmp_path / 'web'
    (web / 'sub').mkdir(parents=True, exist_ok=True)
    (web / 'page.html').write_bytes(PAGE)
    (web / 'sub' / 'index.html').write_bytes(PAGE)
    (web / 'style.css').write_bytes(b'body{}')
    settings = Settings(data_dir=tmp_path / 'room' / 'data', influencer_file=tmp_path / 'accounts.txt',
                        web_dir=web, workroom_label=label)
    httpd = PublicationServer(('127.0.0.1', 0), make_publication_handler(settings))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()

    def request(method, path, headers=None):
        with closing(HTTPConnection(*httpd.server_address, timeout=5)) as conn:
            conn.request(method, path, headers=headers or {})
            response = conn.getresponse()
            return response.status, dict(response.getheaders()), response.read()
    try:
        yield request
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(3)


def test_without_workroom_static_pages_are_unchanged(tmp_path):
    with server(tmp_path, '') as request:
        for path in ('/page.html', '/sub/'):
            status, headers, body = request('GET', path)
            assert status == 200 and body == PAGE
            assert headers['Content-Length'] == str(len(PAGE)) and 'Last-Modified' in headers
        status, headers, body = request('HEAD', '/page.html')
        assert status == 200 and body == b'' and headers['Content-Length'] == str(len(PAGE))
        assert request('GET', '/page.html', {'Range': 'bytes=0-3'})[2] == PAGE
        assert request('GET', '/sub')[0] == 301
        status, _, body = request('GET', '/api/workroom')
        assert status == 200 and json.loads(body) == {'label': '', 'data_dir_name': 'data'}


def test_workroom_strip_is_escaped_and_lengths_match(tmp_path):
    label = '두 번째 <작업실> & "B"'
    with server(tmp_path, label) as request:
        status, headers, body = request('GET', '/page.html')
        assert status == 200 and headers['Content-type'] == 'text/html'  # same header spelling as the base handler
        assert headers['Content-Length'] == str(len(body)) and 'Last-Modified' in headers
        text = body.decode('utf8')
        assert '두 번째 &lt;작업실&gt; &amp; &quot;B&quot; · 작업실 기록은 data' in text
        assert '<작업실>' not in text
        assert text.index('data-hotpost-workroom') > text.index('<body class="x">')
        assert body.replace(body[body.index(b'<div data-hotpost-workroom'):body.index(b'</div>') + 6], b'') == PAGE
        assert request('GET', '/sub/')[2] == body
        status, head_headers, head_body = request('HEAD', '/page.html')
        assert status == 200 and head_body == b'' and head_headers['Content-Length'] == str(len(body))
        assert request('GET', '/page.html', {'Range': 'bytes=0-3'})[2] == body
        future = formatdate(4102444800, usegmt=True)
        status, _, cached = request('GET', '/page.html', {'If-Modified-Since': future})
        assert status == 304 and cached == b''
        assert request('GET', '/page.html', {'If-Modified-Since': formatdate(0, usegmt=True)})[0] == 200
        assert request('GET', '/style.css')[2] == b'body{}'
        assert request('GET', '/sub')[0] == 301
        status, _, raw = request('GET', '/api/workroom')
        assert status == 200 and json.loads(raw) == {'label': label, 'data_dir_name': 'data'}
        assert str(tmp_path).encode() not in raw and str(tmp_path).replace('\\', '\\\\').encode() not in raw


@pytest.mark.parametrize('label', ['', 'B'])
def test_dynamic_data_js_and_api_responses_are_not_decorated(tmp_path, label):
    with server(tmp_path, label) as request:
        status, headers, body = request('GET', '/data.js')
        assert status == 200 and body.startswith(b'window.HOTPOST_REPORT = ')
        assert b'data-hotpost-workroom' not in body
        status, _, body = request('GET', '/api/health')
        assert status == 200 and b'data-hotpost-workroom' not in body

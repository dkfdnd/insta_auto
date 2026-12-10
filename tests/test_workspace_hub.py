from contextlib import closing, contextmanager
from http.client import HTTPConnection
import json
import socket
import threading
from http.server import ThreadingHTTPServer

import pytest

from hotpost.workspace_hub import (
    HubError, head_to_head, load_workspaces, make_hub_handler, two_sided_binomial, verdict,
)
from tests.performance_fixtures import write_installation, write_registry
from tests.test_performance_summary import populated, write_log


@contextmanager
def serving(config):
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_hub_handler(config))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(3)


def call(port, method, path, headers=None):
    with closing(HTTPConnection("127.0.0.1", port, timeout=10)) as conn:
        conn.request(method, path, headers=headers or {})
        response = conn.getresponse()
        return response.status, response.getheader("Content-Type"), response.read()


def free_port():
    with closing(socket.socket()) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def write_config(path, workspaces):
    path.write_text(json.dumps({"workspaces": workspaces}, ensure_ascii=False), "utf-8")
    return path


@pytest.fixture
def hub(tmp_path):
    good = tmp_path / "기존" / "data"
    populated(good)
    broken = tmp_path / "깨짐" / "data"
    write_installation(broken, ["one"])
    (broken / "reference-status.json").write_text("{not json", "utf-8")
    other = tmp_path / "workspace-other"
    other.mkdir()
    with serving(write_config(other / "workspaces.json", [
        {"id": "x", "label": "더미", "url": "http://localhost:1", "data_dir": str(good)}])) as live_port:
        (tmp_path / "local").mkdir()
        config = write_config(tmp_path / "local" / "workspaces.json", [
            {"id": "a", "label": "기존 작업실", "url": f"http://localhost:{live_port}", "data_dir": "../기존/data"},
            {"id": "b", "label": "두 번째 작업실", "url": f"http://127.0.0.1:{free_port()}", "data_dir": str(tmp_path / "없음")},
            {"id": "c", "label": "깨진 작업실", "url": "http://localhost:9", "data_dir": str(broken)},
        ])
        with serving(config) as port:
            yield port, tmp_path


def test_pages_and_assets_are_served_with_get_and_head(hub):
    port, _ = hub
    for path, kind in [("/", "text/html"), ("/compare", "text/html"), ("/compare.js", "text/javascript"),
                       ("/hub.css", "text/css")]:
        status, content_type, body = call(port, "GET", path)
        assert status == 200 and content_type.startswith(kind) and body
        assert call(port, "HEAD", path)[::2] == (200, b"")
    assert b'id="variation-report"' in call(port, "GET", "/compare")[2]
    assert "아직 기록된 변형이 없어요".encode() in call(port, "GET", "/compare")[2]
    assert call(port, "GET", "/nothing")[0] == 404


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
def test_other_methods_are_refused(hub, method):
    assert call(hub[0], method, "/api/comparison")[0] == 405


def test_foreign_host_header_is_refused(hub):
    assert call(hub[0], "GET", "/api/hub", {"Host": "evil.example"})[0] == 403


def test_hub_reports_which_workspace_servers_are_running(hub):
    port, tmp_path = hub
    status, _, body = call(port, "GET", "/api/hub")
    result = json.loads(body)
    assert status == 200
    assert [(item["id"], item["running"]) for item in result["workspaces"]] == [("a", True), ("b", False), ("c", False)]
    assert "data_dir" not in body.decode() and str(tmp_path) not in body.decode()


def test_comparison_shows_readable_workspaces_when_another_fails(hub):
    port, tmp_path = hub
    status, _, body = call(port, "GET", "/api/comparison")
    result = json.loads(body)
    assert status == 200
    first, second, third = result["workspaces"]
    assert first["summary"]["workspace"] == {"label": "기존 작업실"} and first["summary"]["uploads"]
    assert "summary" not in second and "기록 폴더" in second["error"]
    assert "summary" not in third and third["error"] == "기록 파일 형식이 예상과 달라 읽지 못했어요."
    text = body.decode()
    for form in (str(tmp_path), tmp_path.as_posix(), json.dumps(str(tmp_path))[1:-1]):
        assert form not in text
    assert result["head_to_head"] == [] and len(result["records"]) == 0


def test_comparison_carries_each_workspace_journal(tmp_path):
    root = tmp_path / "작업실" / "data"
    populated(root)
    write_log(root, [{"id": "P1", "area": "post_copy", "started_at": "2026-09-01T00:00:00+00:00"}])
    config = write_config(tmp_path / "workspaces.json",
                          [{"id": "b", "label": "두 번째 작업실", "url": "http://localhost:1", "data_dir": str(root)}])
    with serving(config) as port:
        status, _, body = call(port, "GET", "/api/comparison")
    summary = json.loads(body)["workspaces"][0]["summary"]
    assert status == 200 and [(entry["id"], entry["area_label"]) for entry in summary["journal"]] == [("P1", "게시 문구")]
    assert summary["journal"][0]["accounts"]["one"]["n_published"] == 1  # 공유 시각으로 귀속
    assert summary["uploads"][0]["variants"] == {"selection": None, "script": None, "edit": None, "post_copy": "P1"}
    assert summary["uploads"][0]["overlap"] is False
    assert str(tmp_path) not in body.decode() and tmp_path.as_posix() not in body.decode()


def test_missing_or_broken_config_is_explained_in_korean(tmp_path):
    with pytest.raises(HubError, match="없어요"):
        load_workspaces(tmp_path / "workspaces.json")
    (tmp_path / "workspaces.json").write_text("{", "utf-8")
    with pytest.raises(HubError, match="JSON"):
        load_workspaces(tmp_path / "workspaces.json")
    write_config(tmp_path / "workspaces.json", [{"id": "a", "label": "작업실", "url": "https://example.com", "data_dir": "d"}])
    with pytest.raises(HubError, match="localhost"):
        load_workspaces(tmp_path / "workspaces.json")
    with serving(tmp_path / "missing.json") as port:
        status, _, body = call(port, "GET", "/api/comparison")
        assert status == 503 and "작업실 목록 파일" in json.loads(body)["error"]
        assert str(tmp_path) not in body.decode()


def test_relative_data_dir_is_read_from_the_config_folder(tmp_path):
    (tmp_path / "local").mkdir()
    config = write_config(tmp_path / "local" / "workspaces.json",
                          [{"id": "a", "label": "작업실", "url": "http://localhost:8776", "data_dir": "../data"}])
    assert load_workspaces(config)[0]["data_dir"] == (tmp_path / "data").resolve()


def summary(*uploads):
    return {"uploads": [{"account": "acct", "reference_shortcode": ref, "edition": edition, "shortcode": ref + (edition or ""),
                         "published_at": published, "index_d7": index,
                         "checkpoints": {"d7": None if views is None else {"views": views}}}
                        for ref, edition, published, views, index in uploads]}


def matches(wins, total, edition="A"):
    left, right = [], []
    for number in range(total):
        ref = f"REF{number:08d}"
        left.append((ref, edition, "2026-10-01T00:00:00+00:00", 100, 2.0 if number < wins else 0.5))
        right.append((ref, edition, "2026-10-02T00:00:00+00:00", 100, 1.0))
    return [{"id": "a", "label": "기존", "summary": summary(*left)},
            {"id": "b", "label": "두 번째", "summary": summary(*right)}]


@pytest.mark.parametrize("wins,total,expected", [(6, 6, "유력"), (5, 6, "차이 불분명"), (5, 5, "판단 이름")])
def test_record_verdict_thresholds(wins, total, expected):
    pairs, records = head_to_head(matches(wins, total))
    assert len(pairs) == total
    assert records == [{"left": "a", "right": "b", "left_wins": wins, "decided": total,
                        "p_value": round(two_sided_binomial(wins, total), 4), "leader": "a", "verdict": expected}]


def test_binomial_and_verdict_values():
    assert two_sided_binomial(6, 6) == 2 / 64
    assert two_sided_binomial(5, 6) == 14 / 64
    assert two_sided_binomial(0, 6) == 2 / 64 and two_sided_binomial(3, 6) == 1.0
    assert verdict(0, 0) == "판단 이름"


def test_pairs_without_index_are_undecided_and_notes_are_shown():
    workspaces = [
        {"id": "a", "label": "기존", "summary": summary(("REF00000001", "B", "2026-10-01T00:00:00+00:00", 100, None),
                                                      ("REF00000002", "A", "2026-10-01T00:00:00+00:00", 100, 1.5),
                                                      ("REF00000003", None, "2026-10-01T00:00:00+00:00", 100, 1.5))},
        {"id": "b", "label": "두 번째", "summary": summary(("REF00000001", "B", "2026-10-01T00:00:00+00:00", 200, 1.0),
                                                        ("REF00000002", "A", "2026-10-05T00:00:00+00:00", 100, 1.0),
                                                        ("REF00000003", None, "2026-10-01T00:00:00+00:00", 100, 1.0))},
        {"id": "c", "label": "실패", "error": "기록을 읽지 못했어요."},
    ]
    pairs, records = head_to_head(workspaces)
    assert [(pair["edition"], pair["winner"], pair["result"]) for pair in pairs] == [("B", None, "무판정"), ("A", "a", "판정")]
    assert pairs[0]["notes"] == ["구성이 무작위로 뽑혀 서로 다를 수 있음"]
    assert pairs[1]["notes"] == ["게시일이 3일 넘게 차이 나요"] and pairs[1]["gap_days"] == 4.0
    assert pairs[0]["left"]["d7_views"] == 100 and pairs[0]["right"]["d7_views"] == 200
    assert records[0]["decided"] == 1 and records[0]["verdict"] == "판단 이름"

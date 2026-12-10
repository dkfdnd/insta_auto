import json
import threading
from datetime import datetime, timedelta, timezone

import pytest

from hotpost import experiment_log as log
from hotpost.state_lock import file_lock

T0 = datetime(2026, 11, 28, 1, 0, tzinfo=timezone.utc)


@pytest.fixture
def room(tmp_path, monkeypatch):
    root = tmp_path / 'room'
    (root / 'rules').mkdir(parents=True)
    (root / '.hotpost-workroom.json').write_text(json.dumps({'label': '시험 작업실'}), 'utf-8')
    (root / 'rules' / 'script.md').write_text('첫 문장은 질문형', 'utf-8')
    monkeypatch.chdir(root)
    return root


def test_add_list_end_with_area_serials(tmp_path, room):
    data = tmp_path / 'data'
    assert log.read_entries(data) == []
    first = log.add_entry(data, 'script', '첫 문장을 질문형으로', now=T0)
    second = log.add_entry(data, 'script', '끝 문장 바꾸기', now=T0 + timedelta(days=1))
    edit = log.add_entry(data, 'edit', '컷 길이', now=T0)
    copy = log.add_entry(data, 'post_copy', '문구', now=T0)
    pick = log.add_entry(data, 'selection', '후보 기준', now=T0)
    assert [first['id'], second['id'], edit['id'], copy['id'], pick['id']] == ['W1', 'W2', 'E1', 'P1', 'S1']
    assert first['started_at'] == '2026-11-28T01:00:00+00:00' and first['ended_at'] is None
    ended = log.end_entry(data, 'W1', now=T0 + timedelta(hours=5))
    assert ended['ended_at'] == '2026-11-28T06:00:00+00:00'
    saved = json.loads((data / 'experiment-log.json').read_text('utf-8'))
    assert saved['schema'] == 1 and [e['id'] for e in saved['entries']] == ['W1', 'W2', 'E1', 'P1', 'S1']
    assert log.add_entry(data, 'script', '셋째', now=T0)['id'] == 'W3'  # ended entries keep their number
    table = log._table(log.read_entries(data))
    assert '대본' in table and '진행 중' in table and '끝남' in table
    with pytest.raises(log.ExperimentLogError, match='이미 끝난'):
        log.end_entry(data, 'W1')
    with pytest.raises(log.ExperimentLogError, match='없어요'):
        log.end_entry(data, 'W9')


def test_invalid_input_is_refused_in_korean(tmp_path, room):
    with pytest.raises(log.ExperimentLogError, match='영역'):
        log.add_entry(tmp_path, 'voice', '음성')
    with pytest.raises(log.ExperimentLogError, match='제목'):
        log.add_entry(tmp_path, 'script', '  ')
    with pytest.raises(log.ExperimentLogError, match='시작 시각보다'):
        log.add_entry(tmp_path, 'edit', '컷', now=T0)
        log.end_entry(tmp_path, 'E1', now=T0 - timedelta(seconds=1))


def test_attribute_boundaries(tmp_path, room):
    data = tmp_path / 'data'
    log.add_entry(data, 'script', '하나', now=T0)
    log.end_entry(data, 'W1', now=T0 + timedelta(days=2))
    log.add_entry(data, 'script', '둘', now=T0 + timedelta(days=1))
    log.add_entry(data, 'edit', '편집', now=T0)
    entries = log.read_entries(data)
    assert log.attribute(entries, 'script', (T0 - timedelta(seconds=1)).isoformat()) is None
    assert log.attribute(entries, 'script', T0.isoformat()) == 'W1'  # start is inclusive
    assert log.attribute(entries, 'script', '2026-11-29T01:00:00Z') == 'W2'  # latest start wins
    assert log.attribute(entries, 'post_copy', T0.isoformat()) is None
    assert log.attribute(entries, 'edit', '2026-11-28T10:00:00+09:00') == 'E1'
    log.end_entry(data, 'W2', now=T0 + timedelta(days=2))
    entries = log.read_entries(data)
    assert log.attribute(entries, 'script', (T0 + timedelta(days=2)).isoformat()) is None  # end is exclusive


def test_guard_refuses_without_overlap_reason(tmp_path, room):
    seen = []

    def guard(data_dir, area, entries):
        seen.append((area, [e['id'] for e in entries]))
        return '직전 변형의 영상이 아직 5편 미만이에요' if entries else None

    log.add_entry(tmp_path, 'script', '하나', guard=guard)
    with pytest.raises(log.ExperimentLogError, match='5편 미만.*overlap-reason'):
        log.add_entry(tmp_path, 'script', '둘', guard=guard)
    assert [e['id'] for e in log.read_entries(tmp_path)] == ['W1']
    entry = log.add_entry(tmp_path, 'script', '둘', guard=guard, overlap_reason=' 사용자 요청 ')
    assert entry['overlap_reason'] == '사용자 요청'
    assert seen == [('script', []), ('script', ['W1'])]
    assert log.add_entry(tmp_path, 'script', '셋')['id'] == 'W3'  # default: no guard


@pytest.mark.parametrize('content', ['{ broken', '[]', '{"schema": 2, "entries": []}',
                                     '{"schema": 1, "entries": [{"id": "W1"}]}'])
def test_broken_file_raises_plain_korean(tmp_path, content):
    (tmp_path / 'experiment-log.json').write_text(content, 'utf-8')
    with pytest.raises(log.ExperimentLogError, match='변형 일지'):
        log.read_entries(tmp_path)
    with pytest.raises(log.ExperimentLogError):
        log.add_entry(tmp_path, 'script', '하나')
    assert (tmp_path / 'experiment-log.json').read_text('utf-8') == content


def test_files_are_relative_to_workroom_with_sha(tmp_path, room):
    data = tmp_path / 'data'
    entry = log.add_entry(data, 'script', '하나', files=['rules\\script.md', room / '.hotpost-workroom.json'])
    import hashlib
    assert entry['files'] == [
        {'path': 'rules/script.md', 'sha256': hashlib.sha256('첫 문장은 질문형'.encode()).hexdigest()},
        {'path': '.hotpost-workroom.json',
         'sha256': hashlib.sha256((room / '.hotpost-workroom.json').read_bytes()).hexdigest()}]
    raw = (data / 'experiment-log.json').read_text('utf-8')
    assert str(tmp_path) not in raw and str(tmp_path).replace('\\', '/') not in raw
    outside = tmp_path / 'outside.md'
    outside.write_text('x', 'utf-8')
    with pytest.raises(log.ExperimentLogError, match='작업실 폴더 안'):
        log.add_entry(data, 'script', '둘', files=[outside])
    with pytest.raises(log.ExperimentLogError, match='찾지 못했어요'):
        log.add_entry(data, 'script', '둘', files=['rules/none.md'])


def test_files_outside_workroom_are_relative_to_repo(tmp_path, monkeypatch):
    monkeypatch.chdir(log.REPO)
    entry = log.add_entry(tmp_path, 'edit', '편집', files=['hotpost/experiment_log.py'])
    assert entry['files'][0]['path'] == 'hotpost/experiment_log.py'


def test_lock_waits_for_other_writer_then_refuses(tmp_path, room, monkeypatch):
    monkeypatch.setattr(log, '_LOCK_WAIT', 0)
    with file_lock(tmp_path / 'experiment-log.json.lock'):
        with pytest.raises(log.ExperimentLogError, match='쓰는 중'):
            log.add_entry(tmp_path, 'script', '하나')
    assert log.read_entries(tmp_path) == []
    monkeypatch.setattr(log, '_LOCK_WAIT', 10)
    errors = []

    def worker(number):
        try:
            log.add_entry(tmp_path, 'script', f'동시 {number}')
        except Exception as error:  # pragma: no cover - reported below
            errors.append(error)

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    assert sorted(e['id'] for e in log.read_entries(tmp_path)) == sorted(f'W{n}' for n in range(1, 7))


def test_cli_add_list_end(tmp_path, room, monkeypatch, capsys):
    data = tmp_path / 'data'
    monkeypatch.setattr(log, '_data_dir', lambda: data)
    assert log.main(['list']) == 0
    assert '기준(기존 방식)' in capsys.readouterr().out
    assert log.main(['add', '--area', 'script', '--title', '첫 문장을 질문형으로',
                     '--file', 'rules\\script.md']) == 0
    assert 'W1 대본' in capsys.readouterr().out
    assert log.main(['list']) == 0
    out = capsys.readouterr().out
    assert 'W1 | 대본 | 첫 문장을 질문형으로' in out and str(tmp_path) not in out
    assert log.main(['end', 'W1']) == 0
    assert 'W1' in capsys.readouterr().out
    assert log.main(['end', 'W1']) == 1
    assert '이미 끝난' in capsys.readouterr().err


def test_cli_add_uses_the_one_at_a_time_guard_by_default(tmp_path, room, monkeypatch, capsys):
    data = tmp_path / 'data'
    monkeypatch.setattr(log, '_data_dir', lambda: data)
    assert log.main(['add', '--area', 'script', '--title', '첫 변형']) == 0  # 첫 변형은 통과
    capsys.readouterr()
    assert log.main(['add', '--area', 'edit', '--title', '둘째 변형']) == 1  # 성과 자료가 없어도 예외 없이 거절
    err = capsys.readouterr().err
    assert '직전 변형 W1 이후 7일 값이 모인 영상이 0편뿐이에요(5편 필요)' in err and str(tmp_path) not in err
    assert [e['id'] for e in log.read_entries(data)] == ['W1']
    assert log.main(['add', '--area', 'edit', '--title', '둘째 변형', '--overlap-reason', '사용자 요청']) == 0
    assert log.read_entries(data)[-1]['overlap_reason'] == '사용자 요청'
    assert log.main(['end', 'W1']) == 0 and log.main(['end', 'E1']) == 0
    assert log.main(['add', '--area', 'script', '--title', '셋째 변형']) == 0  # 끝나지 않은 변형이 없으면 통과

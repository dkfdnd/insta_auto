"""변형 일지: '내 방식'으로 바꾼 것을 언제·무엇을 바꿨는지 한 줄씩 남긴다.

저장: <data_dir>/experiment-log.json
  {"schema": 1, "entries": [{id, area, title, note, started_at, ended_at, files, overlap_reason}]}
영역(area)별 일련번호: selection=S1.., script=W1.., edit=E1.., post_copy=P1..
기록이 없는 시점은 "기준(기존 방식)"이다(attribute 가 None).

guard(data_dir, area, entries) -> None | str 는 add 직전 검사다. 문자열(거절 사유)을
돌려주면 overlap_reason 이 없을 때 add 를 거절한다. 기본 None 이면 검사하지 않는다.
CLI add 는 performance_summary.variation_guard("한 번에 하나")를 기본 검사로 쓴다.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import time

from .editing_adapter import _atomic_json
from .state_lock import file_lock

FILE = 'experiment-log.json'
SCHEMA = 1
AREAS = {'selection': ('S', '후보 기준'), 'script': ('W', '대본'),
         'edit': ('E', '편집'), 'post_copy': ('P', '게시 문구')}
REPO = Path(__file__).resolve().parents[1]
_LOCK_WAIT = 2.0  # 다른 쓰기가 끝나길 기다리는 최대 초


class ExperimentLogError(ValueError):
    """사용자에게 그대로 보여 줄 쉬운 한국어 오류."""


def _path(data_dir):
    return Path(data_dir) / FILE


def _utc(value):
    if value is None:
        value = datetime.now(timezone.utc)
    elif isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace('Z', '+00:00'))
        except ValueError as error:
            raise ExperimentLogError(f'시각 형식을 알 수 없어요: {value}') from error
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _iso(value):
    return _utc(value).isoformat(timespec='seconds')


def read_entries(data_dir):
    """일지 항목 목록. 파일이 없으면 []."""
    path = _path(data_dir)
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text('utf-8'))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ExperimentLogError(f'변형 일지({FILE})를 읽지 못했어요. 파일이 깨졌을 수 있어요: {error}') from error
    entries = data.get('entries') if isinstance(data, dict) else None
    if (not isinstance(data, dict) or data.get('schema') != SCHEMA or not isinstance(entries, list)
            or not all(isinstance(e, dict) and isinstance(e.get('id'), str) and e.get('area') in AREAS
                       and isinstance(e.get('started_at'), str) for e in entries)):
        raise ExperimentLogError(f'변형 일지({FILE}) 형식이 맞지 않아요. 손으로 고쳤다면 되돌려 주세요.')
    return entries


def _base():
    from .workroom import find_workroom
    room = find_workroom()
    return (room['root'] if room else REPO).resolve()


def _file_records(files):
    base, records = _base(), []
    for given in files:
        path = Path(given)
        if not path.is_absolute():
            path = Path.cwd() / path
        path = path.resolve()
        if not path.is_file():
            raise ExperimentLogError(f'파일을 찾지 못했어요: {given}')
        try:
            relative = path.relative_to(base)
        except ValueError as error:
            where = '작업실' if base != REPO else '저장소'
            raise ExperimentLogError(f'{where} 폴더 안의 파일만 적을 수 있어요: {given}') from error
        records.append({'path': relative.as_posix(),
                        'sha256': hashlib.sha256(path.read_bytes()).hexdigest()})
    return records


def _update(data_dir, change):
    """잠금 안에서 읽고 바꾸고 원자적으로 저장한다."""
    path = _path(data_dir)
    with ExitStack() as stack:
        deadline = time.monotonic() + _LOCK_WAIT
        while True:
            try:
                stack.enter_context(file_lock(path.with_name(FILE + '.lock')))
                break
            except ValueError as error:
                if time.monotonic() >= deadline:
                    raise ExperimentLogError('다른 곳에서 변형 일지를 쓰는 중이에요. 잠시 뒤 다시 해 주세요.') from error
                time.sleep(0.05)
        entries = read_entries(data_dir)
        result = change(entries)
        _atomic_json(path, {'schema': SCHEMA, 'entries': entries})
        return result


def add_entry(data_dir, area, title, note="", files=(), overlap_reason=None, now=None, guard=None):
    if area not in AREAS:
        raise ExperimentLogError(f'영역은 {", ".join(AREAS)} 중 하나여야 해요: {area}')
    if not isinstance(title, str) or not title.strip():
        raise ExperimentLogError('무엇을 바꿨는지 제목을 한 줄로 적어 주세요.')
    reason = overlap_reason.strip() if isinstance(overlap_reason, str) and overlap_reason.strip() else None
    records = _file_records(files)
    started = _iso(now)

    def change(entries):
        if guard is not None and reason is None:
            refused = guard(data_dir, area, entries)
            if refused:
                raise ExperimentLogError(f'지금은 새 변형을 남길 수 없어요: {refused} '
                                         '(꼭 해야 하면 겹치는 이유를 --overlap-reason 으로 적어 주세요)')
        prefix = AREAS[area][0]
        numbers = [int(e['id'][1:]) for e in entries
                   if e['id'][:1] == prefix and e['id'][1:].isdigit()]
        entry = {'id': f'{prefix}{max(numbers, default=0) + 1}', 'area': area, 'title': title.strip(),
                 'note': (note or '').strip(), 'started_at': started, 'ended_at': None,
                 'files': records, 'overlap_reason': reason}
        entries.append(entry)
        return entry

    return _update(data_dir, change)


def end_entry(data_dir, entry_id, now=None):
    ended = _iso(now)

    def change(entries):
        for entry in entries:
            if entry['id'] == entry_id:
                if entry.get('ended_at'):
                    raise ExperimentLogError(f'{entry_id} 은(는) 이미 끝난 변형이에요.')
                if _utc(ended) < _utc(entry['started_at']):
                    raise ExperimentLogError(f'{entry_id} 의 끝 시각이 시작 시각보다 앞서요.')
                entry['ended_at'] = ended
                return entry
        raise ExperimentLogError(f'일지에 {entry_id} 이(가) 없어요. list 로 번호를 확인해 주세요.')

    return _update(data_dir, change)


def attribute(entries, area, when_iso):
    """when 시점에 그 영역에서 적용 중이던 변형 id. 없으면 None(기준·기존 방식).

    시작 시각은 포함, 끝 시각은 제외한다. 여럿이면 가장 늦게 시작한 것.
    """
    when = _utc(when_iso)
    best = None
    for entry in entries:
        if entry.get('area') != area:
            continue
        started = _utc(entry['started_at'])
        ended = entry.get('ended_at')
        if started <= when and (not ended or when < _utc(ended)):
            if best is None or started >= best[0]:
                best = (started, entry['id'])
    return best[1] if best else None


def _local(value):
    return _utc(value).astimezone().strftime('%Y-%m-%d %H:%M')


def _table(entries):
    if not entries:
        return '아직 남긴 변형이 없어요. 지금은 모든 영역이 기준(기존 방식)이에요.'
    lines = ['번호 | 영역 | 제목 | 시작 | 상태']
    for entry in entries:
        state = f'끝남 {_local(entry["ended_at"])}' if entry.get('ended_at') else '진행 중'
        if entry.get('overlap_reason'):
            state += ' (겹침 사유 있음)'
        lines.append(' | '.join((entry['id'], AREAS[entry['area']][1], entry.get('title', ''),
                                 _local(entry['started_at']), state)))
    return '\n'.join(lines)


def _data_dir():
    from .config import load_settings
    return load_settings(create_dirs=False).data_dir


def main(argv=None):
    parser = argparse.ArgumentParser(description='변형 일지: 바꾼 것을 한 줄씩 남기고 본다.')
    sub = parser.add_subparsers(dest='command', required=True)
    add = sub.add_parser('add', help='새 변형 남기기')
    add.add_argument('--area', required=True, choices=list(AREAS),
                     help='selection=후보 기준, script=대본, edit=편집, post_copy=게시 문구')
    add.add_argument('--title', required=True, help='무엇을 바꿨는지 한 줄')
    add.add_argument('--note', default='', help='덧붙일 설명')
    add.add_argument('--file', action='append', default=[], help='바꾼 파일(여러 번 가능)')
    add.add_argument('--overlap-reason', default=None, help='다른 변형과 겹쳐도 남겨야 하는 이유')
    sub.add_parser('list', help='남긴 변형 보기')
    finish = sub.add_parser('end', help='변형 끝내기')
    finish.add_argument('entry_id', help='예: W1')
    args = parser.parse_args(argv)
    try:
        data_dir = _data_dir()
        if args.command == 'add':
            from .performance_summary import variation_guard  # 한 번에 하나: CLI 의 기본 검사
            entry = add_entry(data_dir, args.area, args.title, note=args.note, files=args.file,
                              overlap_reason=args.overlap_reason, guard=variation_guard)
            print(f'일지에 남겼어요: {entry["id"]} {AREAS[entry["area"]][1]} · {entry["title"]} '
                  f'(시작 {_local(entry["started_at"])})')
        elif args.command == 'list':
            print(_table(read_entries(data_dir)))
        else:
            entry = end_entry(data_dir, args.entry_id)
            print(f'{entry["id"]} 을(를) 끝냈어요 (끝 {_local(entry["ended_at"])}).')
    except (ExperimentLogError, RuntimeError, ValueError, OSError) as error:
        print(f'오류: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())

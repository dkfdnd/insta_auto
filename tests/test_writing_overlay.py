import hashlib
import json

import pytest

from hotpost.writing import contract

RULES = contract.Path(contract.__file__).with_name('RULES.md')


def _room(tmp_path, monkeypatch, script=None):
    room = tmp_path / 'room'
    (room / 'rules').mkdir(parents=True)
    (room / '.hotpost-workroom.json').write_text(json.dumps({'label': '시험 작업실'}), 'utf-8')
    if script is not None:
        (room / 'rules' / 'script.md').write_bytes(script)
    monkeypatch.chdir(room)
    return room


@pytest.mark.parametrize('place', ['no_marker', 'marker_without_file', 'empty_file'])
@pytest.mark.parametrize('mode', [None, 'self_shot'])
def test_prompt_is_unchanged_without_overlay(tmp_path, monkeypatch, place, mode):
    monkeypatch.chdir(tmp_path)
    baseline = contract.snapshot(mode)
    if place != 'no_marker':
        _room(tmp_path, monkeypatch, b'  \n' if place == 'empty_file' else None)
    assert contract.snapshot(mode) == baseline
    if mode is None:
        assert baseline['prompt'] == RULES.read_text('utf-8')
        assert baseline['version'] == contract.VERSION
    assert baseline['sha256'] == hashlib.sha256(baseline['prompt'].encode()).hexdigest()


def test_original_module_gives_identical_snapshot(tmp_path, monkeypatch):
    import importlib.util
    path = (contract.Path(contract.__file__).resolve().parents[2] / 'local' / 'shared-pc-backup-20261128'
            / 'hotpost' / 'writing' / 'contract.py')
    if not path.is_file():
        pytest.skip('original contract backup is only on the operating PC')
    spec = importlib.util.spec_from_file_location('_contract_before_overlay', path)
    original = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(original)
    # The backup lives elsewhere; point its RULES.md lookup at the live file.
    monkeypatch.setattr(original, '__file__', contract.__file__)
    _room(tmp_path, monkeypatch)
    for mode in (None, 'self_shot'):
        assert original.snapshot(mode) == contract.snapshot(mode)


@pytest.mark.parametrize('mode', [None, 'self_shot'])
def test_overlay_is_appended_at_the_end_and_changes_identity(tmp_path, monkeypatch, mode):
    monkeypatch.chdir(tmp_path)
    baseline = contract.snapshot(mode)
    raw = '﻿첫 문장은 질문형으로 시작한다.\n'.encode('utf-8')
    _room(tmp_path, monkeypatch, raw)
    current = contract.snapshot(mode)
    assert current['prompt'] == (baseline['prompt'] + '\n\n' + contract.OVERLAY_HEADING
                                 + '\n첫 문장은 질문형으로 시작한다.')
    assert current['prompt'].endswith('첫 문장은 질문형으로 시작한다.')
    assert current['version'] == baseline['version'] + '-workroom-' + hashlib.sha256(raw).hexdigest()[:12]
    assert current['sha256'] == hashlib.sha256(current['prompt'].encode()).hexdigest() != baseline['sha256']
    assert contract.receipt(current) != contract.receipt(baseline)
    if mode is None:
        assert contract.receipt() == contract.receipt(current)

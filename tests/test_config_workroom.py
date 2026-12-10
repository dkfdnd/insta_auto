"""Workroom marker guard: no marker keeps the original settings; a marker moves every record to its data."""
import json
import os
from pathlib import Path

import pytest

from hotpost import config
from hotpost.config import Settings, load_settings
from hotpost.workroom import MARKER, WorkroomError, find_workroom


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    """Fake repository root without config.json and no HOTPOST_* overrides."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    monkeypatch.setattr(config, 'ROOT', repo)
    for key in list(os.environ):
        if key.startswith('HOTPOST_') or key == 'IG_USER':
            monkeypatch.delenv(key)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def room(base, settings=None, shared=None, **extra):
    base.mkdir(parents=True, exist_ok=True)
    marker = {'label': '두 번째 작업실', 'data_dir': 'data', 'settings': settings or {}, 'shared': shared or {}}
    marker.update(extra)
    (base / MARKER).write_text(json.dumps(marker, ensure_ascii=False), 'utf8')
    return base


def test_without_marker_settings_are_the_historical_defaults(isolated):
    s = load_settings(create_dirs=False)
    assert find_workroom() is None
    assert s.data_dir == Settings().data_dir == Path(config.__file__).resolve().parent.parent / 'data'
    assert s.to_dict() == Settings().to_dict()
    assert s.workroom_label == '' and s.source_model_dir == s.data_dir / 'models'


def test_marker_moves_data_dir_and_is_found_from_a_subfolder(isolated, monkeypatch):
    base = room(isolated / 'workroom_b')
    nested = base / 'a' / 'b'
    nested.mkdir(parents=True)
    monkeypatch.chdir(nested)
    s = load_settings(create_dirs=False)
    assert s.data_dir == (base / 'data').resolve()
    assert s.workroom_label == '두 번째 작업실'
    found = find_workroom()
    assert found['root'] == base.resolve() and found['settings'] == {} and found['shared'] == {}
    assert s.db_path == s.data_dir / 'hotpost.db'
    assert s.source_model_dir == s.data_dir / 'models'


def test_create_dirs_stays_inside_the_workroom(isolated, monkeypatch):
    base = room(isolated / 'workroom_b', shared={'models': True})
    monkeypatch.chdir(base)
    monkeypatch.setenv('HOTPOST_WEB_DIR', str(isolated / 'web'))
    s = load_settings()
    assert (base / 'data' / 'sessions').is_dir()
    assert not (base / 'data' / 'models').exists()  # shared models are read from the original data
    assert s.source_model_dir == Settings().data_dir / 'models'
    assert s.source_tessdata_dir == Settings().data_dir / 'models' / 'tessdata'


def test_data_dir_environment_must_match_the_workroom(isolated, monkeypatch):
    base = room(isolated / 'workroom_b')
    monkeypatch.chdir(base)
    monkeypatch.setenv('HOTPOST_DATA_DIR', str(isolated / 'other'))
    with pytest.raises(RuntimeError, match='HOTPOST_DATA_DIR'):
        load_settings(create_dirs=False)
    monkeypatch.setenv('HOTPOST_DATA_DIR', str(base / 'data'))
    assert load_settings(create_dirs=False).data_dir == (base / 'data').resolve()


def test_marker_settings_sit_between_config_json_and_environment(isolated, monkeypatch):
    (config.ROOT / 'config.json').write_text(json.dumps({'acquisition_min_views': 5, 'top_topics': 7}), 'utf8')
    base = room(isolated / 'workroom_b', settings={'acquisition_min_views': 50_000, 'hot_multiplier': 2,
                                                   'production_enabled': True, 'script_model': 'm'})
    monkeypatch.chdir(base)
    s = load_settings(create_dirs=False)
    assert (s.acquisition_min_views, s.top_topics, s.hot_multiplier) == (50_000, 7, 2.0)
    assert s.production_enabled is True and s.script_model == 'm'
    monkeypatch.setenv('HOTPOST_ACQUISITION_MIN_VIEWS', '9')
    assert load_settings(create_dirs=False).acquisition_min_views == 9


@pytest.mark.parametrize('values, message', [
    ({'data_dir': 'x'}, '경로'), ({'web_dir': 'x'}, '경로'), ({'auto_capcut_root': 'x'}, '경로'),
    ({'no_such_setting': 1}, '없는 설정'), ({'db_path': 'x'}, '없는 설정'),
    ({'workroom_label': 'x'}, '없는 설정'), ({'acquisition_min_views': '1'}, '형식'),
    ({'acquisition_min_views': 1.5}, '형식'), ({'production_enabled': 1}, '형식'),
])
def test_marker_settings_reject_paths_unknown_keys_and_wrong_types(isolated, monkeypatch, values, message):
    monkeypatch.chdir(room(isolated / 'workroom_b', settings=values))
    with pytest.raises(RuntimeError, match=message):
        load_settings(create_dirs=False)


@pytest.mark.parametrize('text', ['{broken', '[]', '{"data_dir": "data"}', '{"label": ""}',
                                  '{"label": "x", "settings": []}', '{"label": "x", "extra": 1}',
                                  '{"label": "x", "shared": {"models": "yes"}}',
                                  '{"label": "x", "shared": {"thumbs": true}}', '{"label": "x", "data_dir": 3}'])
def test_broken_marker_is_an_error_not_a_silent_fallback(isolated, monkeypatch, text):
    (isolated / MARKER).write_text(text, 'utf8')
    with pytest.raises(WorkroomError):
        find_workroom()
    with pytest.raises(RuntimeError):
        load_settings(create_dirs=False)


def test_marker_with_byte_order_mark_is_accepted(isolated):
    (isolated / MARKER).write_text('﻿{"label": "B"}', 'utf8')
    assert load_settings(create_dirs=False).data_dir == (isolated / 'data').resolve()


def test_workroom_data_cannot_be_the_original_data(isolated, monkeypatch):
    original = isolated / 'original-data'
    (config.ROOT / 'config.json').write_text(json.dumps({'data_dir': str(original)}), 'utf8')
    monkeypatch.chdir(room(isolated / 'workroom_b', data_dir=str(original)))
    with pytest.raises(RuntimeError, match='공용 폴더'):
        load_settings(create_dirs=False)


def test_workroom_data_cannot_sit_inside_the_shared_folders(isolated, monkeypatch):
    original = isolated / 'original-data'
    (config.ROOT / 'config.json').write_text(json.dumps({'data_dir': str(original)}), 'utf8')
    for inside in (original / 'sub', config.ROOT, config.ROOT / 'data' / 'mine'):
        monkeypatch.chdir(room(isolated / f'workroom_{inside.name}', data_dir=str(inside)))
        with pytest.raises(RuntimeError, match='공용 폴더'):
            load_settings(create_dirs=False)


def test_whoami_reports_the_active_workroom(isolated, monkeypatch, capsys):
    from hotpost.workroom import main
    assert main(['whoami']) == 0
    plain = json.loads(capsys.readouterr().out)
    assert plain['workroom'] is False and plain['data_dir'] == str(Settings().data_dir)
    base = room(isolated / 'workroom_b')
    monkeypatch.chdir(base)
    assert main(['whoami']) == 0
    out = capsys.readouterr().out
    assert out.count('\n') == 1
    active = json.loads(out)
    assert active == {'workroom': True, 'label': '두 번째 작업실', 'root': str(base.resolve()),
                      'data_dir': str((base / 'data').resolve())}
    assert not (base / 'data').exists()  # whoami never creates folders


def test_write_report_keeps_shared_web_data_js_for_the_original_only(tmp_path):
    from hotpost.report import write_report
    web = tmp_path / 'web'
    web.mkdir()
    for label in ('', '두 번째 작업실'):
        data = tmp_path / (label or 'plain') / 'data'
        data.mkdir(parents=True)
        write_report(Settings(data_dir=data, web_dir=web, workroom_label=label), {'posts': [label]})
        assert json.loads((data / 'report.json').read_text('utf8')) == {'posts': [label]}
        if label:
            assert (data / 'data.js').is_file()
        else:
            assert not (data / 'data.js').exists()
    assert json.dumps(['']) in (web / 'data.js').read_text('utf8')  # untouched by the workroom run


def test_reference_registry_defaults_follow_settings_data_dir(isolated, monkeypatch, capsys):
    from hotpost import reference_registry
    from hotpost.reference_registry import _default_data_path, load, main
    repo_data = isolated / 'repo' / 'data'
    monkeypatch.setattr(config, 'load_settings', lambda **_: Settings(data_dir=repo_data))
    monkeypatch.chdir(isolated / 'repo')
    # The original user in the repository keeps the exact historical relative paths.
    assert _default_data_path('reference-status.json') == Path('data/reference-status.json')
    assert _default_data_path('report.json') == Path('data/report.json')
    monkeypatch.chdir(isolated)
    assert _default_data_path('report.json') == repo_data / 'report.json'
    monkeypatch.undo()

    for key in list(os.environ):
        if key.startswith('HOTPOST_'):
            monkeypatch.delenv(key)
    monkeypatch.setattr(config, 'ROOT', isolated / 'repo')
    base = room(isolated / 'workroom_b')
    (base / 'data').mkdir()
    report = {'is_sample': False, 'generated_at': 1_790_000_000, 'collection_started_at': 1_789_990_000,
              'posts': [{'shortcode': 'roomreel', 'username': 'example', 'kind': 'reel', 'tier': 1,
                         'url': 'https://www.instagram.com/reel/roomreel/', 'taken_at': 1_789_990_000,
                         'hot_detected_at': 1_789_990_000, 'rank_score': 1, 'views': 100,
                         'assessment': {'status': 'provisional'}, 'metric_status': {'views': 'observed'}}]}
    (base / 'data' / 'report.json').write_text(json.dumps(report), 'utf8')
    nested = base / 'sub'
    nested.mkdir()
    monkeypatch.chdir(nested)
    main(['sync'])
    registry = load(base / 'data' / 'reference-status.json')
    assert 'roomreel' in registry['posts']
    assert registry['report']['path'] == str((base / 'data' / 'report.json').resolve())
    assert not (nested / 'data').exists()
    capsys.readouterr()
    main(['list'])
    assert 'roomreel' in capsys.readouterr().out
    # Explicit arguments are still respected as given.
    other = isolated / 'explicit.json'
    main(['--registry', str(other), 'list'])
    assert 'roomreel' not in capsys.readouterr().out and not other.exists()
    assert reference_registry.main is main

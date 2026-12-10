import json
import random

import pytest

from hotpost import reference_variants as rv
from hotpost.reference_registry import _aggregate, context, load, mark, sync


def report(*codes):
    return {'is_sample': False, 'generated_at': 1, 'collection_started_at': 1,
            'posts': [{'shortcode': code, 'kind': 'reel', 'tier': 1, 'taken_at': 1_790_000_000 + i,
                       'rank_score': 10 - i} for i, code in enumerate(codes)]}


def test_draw_always_meets_the_axis_constraints():
    rng = random.Random(7)
    for _ in range(200):
        data = rv.check(rv.draw('Ab-c_1', rng))
        for variant in rv.FREE_VARIANTS:
            choice = data['variants'][variant]
            assert len(choice) >= 3 and rv.VISIBLE_AXES & set(choice)
            assert not {'narration', 'rhythm'} & set(choice)
        left, right = ({**rv.standard_values(), **data['variants'][v]} for v in rv.FREE_VARIANTS)
        assert sum(left[a] != right[a] for a in rv.AXES) >= 3


def test_saved_legacy_draw_is_readable_but_not_accepted_for_new_production():
    legacy = rv.draw('code', random.Random(3))
    legacy['schema_version'] = 1
    legacy['variants']['B'] = {'structure': '리스트형(3가지)', 'length': '35~45초',
                               'sfx': '본문 효과음 다수'}
    legacy['variants']['C'] = {'narration': '반말 독백', 'rhythm': '긴 원테이크',
                               'design': '다른 폰트·색·크기'}
    rv.check(legacy)
    with pytest.raises(ValueError, match='narration'):
        rv.check(legacy, current=True)


@pytest.mark.parametrize('change, message', [
    (lambda d: d.update(method='hand-picked'), 'random draw'),
    (lambda d: d['variants'].update(B={'structure': '비포/애프터', 'length': '15~20초'}), 'at least 3 axes'),
    (lambda d: d['variants'].update(B={'length': '15~20초', 'sfx': '본문 효과음 다수', 'cta': 'CTA 없음'}),
     'visible axis'),
    (lambda d: d['variants'].update(C=dict(d['variants']['B'])), 'differ on at least'),
    (lambda d: d['variants']['B'].update(structure='문제→해결 다섯 단계(기준편)'), 'non-standard'),
])
def test_check_rejects_hand_edits(change, message):
    data = rv.draw('code', random.Random(1))
    change(data)
    with pytest.raises(ValueError, match=message):
        rv.check(data)


def test_redraw_replaces_one_axis_once_with_a_reason():
    data = rv.draw('code', random.Random(3))
    axis = sorted(data['variants']['B'])[0]
    before = data['variants']['B'][axis]
    with pytest.raises(ValueError, match='reason'):
        rv.redraw(data, 'B', axis, ' ', random.Random(4))
    rv.redraw(data, 'B', axis, '포장 없는 제품', random.Random(4))
    assert data['variants']['B'][axis] != before and data['redraws'][0]['reason'] == '포장 없는 제품'
    rv.check(data)
    with pytest.raises(ValueError, match='already redrawn'):
        rv.redraw(data, 'B', axis, '다시', random.Random(5))


def test_variant_ids_keep_shortcode_characters():
    assert rv.split('Ab-c_1.B') == ('Ab-c_1', 'B')
    assert rv.split('Ab-c_1') == ('Ab-c_1', None)
    assert rv.split('weird.Z') == ('weird.Z', None)
    assert rv.is_free('x.C') and not rv.is_free('x.A') and not rv.is_free('x')


def bind(**extra):
    return {'task_id': 'task', 'run_id': 'run', 'owner': 'producer', 'monitor': 'watcher', **extra}


def test_registry_tracks_each_variant_and_derives_the_reference_state(tmp_path):
    registry = load(tmp_path / 'registry.json')
    sync(registry, report('ref', 'other'), 'report.json')
    with pytest.raises(ValueError, match='audited not_started'):
        mark(registry, 'ref.A', 'in_progress', 'start', expected='not_started', **bind())
    mark(registry, 'ref', 'not_started', 'No existing work found', expected='unknown')
    before = json.loads(json.dumps(registry))
    with pytest.raises(ValueError, match='separate owner/monitor'):
        mark(registry, 'ref.A', 'in_progress', 'start', expected='not_started')
    assert registry == before  # a refused first variant mark does not create variants

    mark(registry, 'ref.A', 'in_progress', 'A started', expected='not_started', **bind())
    post = registry['posts']['ref']
    assert {v: p['state'] for v, p in post['variants'].items()} == {
        'A': 'in_progress', 'B': 'not_started', 'C': 'not_started'}
    assert post['production']['state'] == 'in_progress' and post['production']['variants_mode']
    with pytest.raises(ValueError, match='mark ref.A'):
        mark(registry, 'ref', 'paused', 'stop', expected='in_progress')
    with pytest.raises(ValueError, match='Another video is in progress: ref.A'):
        mark(registry, 'ref.B', 'in_progress', 'B too', expected='not_started', **bind())
    with pytest.raises(ValueError, match='Another video is in progress: ref'):
        mark(registry, 'other', 'in_progress', 'other', expected='unknown',
             task_id='t2', run_id='r2', owner='p2', monitor='w2')

    mark(registry, 'ref.A', 'paused', 'User stopped A', expected='in_progress')
    assert post['production']['state'] == 'paused'
    with pytest.raises(ValueError, match='name every held video ID'):
        mark(registry, 'ref.B', 'in_progress', 'B', expected='not_started', **bind())
    mark(registry, 'ref.B', 'in_progress', 'User chose B after seeing A paused', expected='not_started',
         new_over_paused=['ref.A'], reason='User explicitly moved to B', **bind(owner='p3', monitor='w3'))
    assert registry['posts']['ref']['variants']['A']['state'] == 'paused'
    assert context(registry, 'ref')['variants'] == {'A': 'paused', 'B': 'in_progress', 'C': 'not_started'}
    assert context(registry, 'ref.B')['video_id'] == 'ref.B'


def test_reference_completes_only_with_all_three_and_exposes_the_standard_file():
    post = {'production': {'state': 'in_progress', 'history': []},
            'variants': {v: {'state': 'completed', 'stage': 'deliver', 'final_sha256': v * 64,
                             'qa_evidence': f'/qa-{v}.json', 'qa_record_sha256': 'r', 'cover_sha256': 'c',
                             'run_id': f'run-{v}'} for v in rv.VARIANTS}}
    post['variants']['C']['state'] = 'in_progress'
    _aggregate(post, 'ref', 'C', 'C running', 'now')
    assert post['production']['state'] == 'in_progress'
    post['variants']['C']['state'] = 'completed'
    _aggregate(post, 'ref', 'C', 'C done', 'later')
    assert post['production']['state'] == 'completed'
    assert post['production']['final_sha256'] == 'A' * 64 and post['production']['qa_evidence'] == '/qa-A.json'
    assert post['production']['history'][-1]['to'] == 'completed'


def started(tmp_path, *codes):
    registry = load(tmp_path / 'registry.json')
    sync(registry, report(*codes), 'report.json')
    for code in codes:
        mark(registry, code, 'not_started', 'No existing work found', expected='unknown')
    return registry


def test_not_selected_variants_are_not_held_and_complete_the_reference(tmp_path):
    # 사용자 결정 2026-11-24: 고르지 않은 편은 보류로 세지 않고 레퍼런스 완료 집계에서 뺀다.
    from hotpost.reference_registry import start_conflicts
    registry = started(tmp_path, 'ref', 'next')
    mark(registry, 'ref.C', 'in_progress', 'C started', expected='not_started', stage='source', **bind())
    mark(registry, 'ref.A', 'paused', 'held while C runs', expected='not_started')
    with pytest.raises(ValueError, match='selection decision'):
        mark(registry, 'ref.A', 'not_selected', 'user picked C only', expected='paused')
    mark(registry, 'ref.A', 'not_selected', 'user picked C only', expected='paused',
         reason='사용자: 이 레퍼런스는 3안만')
    mark(registry, 'ref.B', 'not_selected', 'user picked C only', expected='not_started',
         reason='사용자: 이 레퍼런스는 3안만')
    post = registry['posts']['ref']
    post['variants']['C'].update(state='completed', stage='edit', final_sha256='c' * 64,
                                 qa_evidence='/qa-C.json', run_id='run-C')
    from hotpost.reference_registry import _aggregate
    _aggregate(post, 'ref', 'C', 'C done', 'later')
    assert post['production']['state'] == 'completed'
    assert post['production']['stage'] == 'deliver'
    assert post['production']['qa_evidence'] == '/qa-C.json'  # A가 선택되지 않으면 처음 완료된 편
    assert start_conflicts(registry, 'next', 'A') == ([], [])
    mark(registry, 'next.A', 'in_progress', 'next starts without naming unselected IDs',
         expected='not_started', **bind(owner='p2', monitor='w2'))
    assert context(registry, 'ref.A')['next_action'] == 'skip_until_user_selects_again'


def test_not_selected_transitions_need_a_reason_and_allow_reselection(tmp_path):
    registry = started(tmp_path, 'ref')
    mark(registry, 'ref.A', 'in_progress', 'A started', expected='not_started', **bind())
    with pytest.raises(ValueError, match='Only not_started or paused'):
        mark(registry, 'ref.A', 'not_selected', 'stop', expected='in_progress', reason='x')
    mark(registry, 'ref.B', 'not_selected', 'user picked A only', expected='not_started', reason='1안만')
    with pytest.raises(ValueError, match='start again'):
        mark(registry, 'ref.B', 'paused', 'hold', expected='not_selected')
    with pytest.raises(ValueError, match='Only not_started or paused'):
        mark(registry, 'ref.B', 'not_selected', 'again', expected='not_selected', reason='1안만')
    mark(registry, 'ref.A', 'paused', 'user stopped A', expected='in_progress')
    mark(registry, 'ref.B', 'in_progress', 'user selected B again', expected='not_selected',
         new_over_paused=['ref.A'], reason='사용자가 2안을 다시 선택', **bind(owner='p3', monitor='w3'))
    assert registry['posts']['ref']['variants']['B']['state'] == 'in_progress'
    assert registry['posts']['ref']['production']['state'] == 'in_progress'
    assert registry['posts']['ref']['production']['stage'] == 'B:'


def test_only_unselected_variants_leave_a_not_selected_reference(tmp_path):
    registry = started(tmp_path, 'ref')
    for v in rv.VARIANTS:
        mark(registry, f'ref.{v}', 'not_selected', 'user chose another reference', expected='not_started',
             reason='다른 레퍼런스로 제작')
    assert registry['posts']['ref']['production']['state'] == 'not_selected'
    assert registry['posts']['ref']['production']['stage'] is None


def test_normalize_completed_stages_keeps_states_and_history(tmp_path):
    from hotpost.reference_registry import normalize_completed_stages
    registry = started(tmp_path, 'ref')
    mark(registry, 'ref.A', 'in_progress', 'A started', expected='not_started', stage='source', **bind())
    post = registry['posts']['ref']
    for v, stage in (('A', 'source'), ('B', 'edit'), ('C', 'completed')):
        post['variants'][v].update(state='completed', stage=stage)
    _aggregate(post, 'ref', 'C', 'done', 'later')
    post['production']['stage'] = 'C:completed'  # 이전 집계 방식의 값
    history = json.loads(json.dumps(post['variants']['A']['history']))
    changes = normalize_completed_stages(registry, 'now')
    assert {item[0] for item in changes} == {'ref.A', 'ref.B', 'ref.C', 'ref'}
    assert {v: post['variants'][v]['stage'] for v in rv.VARIANTS} == dict.fromkeys(rv.VARIANTS, 'deliver')
    assert post['variants']['A']['stage_normalized'] == {'from': 'source', 'at': 'now'}
    assert post['variants']['A']['history'] == history
    assert post['production']['stage'] == 'deliver' and post['production']['state'] == 'completed'
    assert normalize_completed_stages(registry, 'again') == []

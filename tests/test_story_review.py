from copy import deepcopy
from hashlib import sha256
import json

from hotpost.reference_story import reference_frame, reference_story
from hotpost.story_review import build_story


def test_story_binds_the_exact_script_to_rendered_times_and_recorded_reasons():
    script = '좁은 식탁에서 자리가 나왔어요! 상판이 1.5배 펼쳐져요. 댓글에 “나도” 남겨주세요.'
    qa = {'video_id': 'post.B', 'run_id': 'run', 'artifacts': {'script': {'sha256': 'same'}}}
    plan = {'cues': [
        {'id': '1', 'text': '좁은 식탁에서 자리가', 'start': 0, 'end': 1.1},
        {'id': '2', 'text': '나왔어요', 'start': 1.1, 'end': 2},
        {'id': '3', 'text': '상판이 1.5배 펼쳐져요', 'start': 2, 'end': 4.4},
        {'id': '4', 'text': '댓글에 나도 남겨주세요', 'start': 4.4, 'end': 5.9},
    ]}
    plan['caption_sync'] = {'rows': [{'cue': cue['id'], 'text': cue['text'], 'caption_start': cue['start'] + 0.1}
                                     for cue in plan['cues']]}
    plan['beats'] = [{'id': 'proof', 'role': '상판이 펼쳐지는 시연'}, {'id': 'unused', 'role': '다른 제품 시연'}]
    plan['rendered_clips'] = [{'beat_id': 'proof', 'start': 2.35, 'duration': 1.3}]
    gate = {**qa, 'stage': 'script', 'outputs': {'selected_script': [{'sha256': 'same'}]},
            'answers': {'script_hook': {'review': {'script_sha256': 'same', 'opening_quote': script.split('!')[0] + '!',
                                                   'why_keep_watching': '자리가 어디서 생기는지 보여준다.'}}}}

    story = build_story(script, qa, plan, gate)
    assert story['reason'] == '자리가 어디서 생기는지 보여준다.'
    assert [line['start'] for line in story['lines']] == [0.1, 2.1, 4.5]
    assert story['lines'][1]['text'] == '상판이 1.5배 펼쳐져요.'
    assert story['lines'][1]['roles'] == ['demonstration']
    assert story['lines'][1]['scenes'] == [{'start': 2.35, 'text': '상판이 펼쳐지는 시연'}]
    assert story['lines'][2]['roles'] == ['cta']

    changed = deepcopy(gate)
    changed['run_id'] = 'another-run'
    assert not build_story(script, qa, plan, changed)['reason']


def test_missing_and_unrelated_cues_cannot_invent_timestamps_or_treat_a_middle_cta_as_last():
    script = '어두운 방이에요! 댓글에 나도 남겨주세요. 그 뒤에 불이 켜졌어요.'
    story = build_story(script, {}, {'cues': [{'text': '다른 영상이에요', 'start': 3, 'end': 4}]}, None)
    assert all('start' not in line for line in story['lines'])
    assert story['lines'][1]['roles'] == ['middle_cta']


def test_original_markers_and_edition_notes_do_not_follow_replaced_media_or_script(tmp_path):
    code = 'Example7Ab_'
    folder = tmp_path / 'post-preparations' / code / 'reference'
    folder.mkdir(parents=True)
    media = folder / 'ref.mp4'
    media.write_bytes(b'original mp4')
    marker = {'start': 0.3, 'kind': '첫 장면', 'text': '상판을 들어 올린다.'}
    edit = {'script_sha256': 'script-version', 'video_sha256': 'edit-version',
            'kept': '작은 식탁의 확장', 'demo': {'start': 4.3, 'text': '상판이 넓어진다.'}}
    (tmp_path / 'reference-story-observations.json').write_text(json.dumps({
        code: {'sha256': sha256(media.read_bytes()).hexdigest(), 'markers': [marker], 'editions': {code + '.B': edit}}
    }), encoding='utf-8')

    original = reference_story(tmp_path, code, code + '.B', 'script-version', 'edit-version')
    assert original['markers'] == [{**marker, 'quote': ''}]
    assert original['adaptation']['demo']['start'] == 4.3
    media.write_bytes(b'a different original')
    revised = reference_story(tmp_path, code, code + '.B', 'script-version', 'new-edit-version')
    assert revised['markers'] == []
    assert 'demo' not in revised['adaptation']
    assert reference_story(tmp_path, code, code + '.A', 'script-version', 'edit-version')['adaptation'] == {}


def test_reference_frames_are_explicit_and_hash_bound(tmp_path):
    code = 'Example7Ab_'
    folder = tmp_path / 'post-preparations' / code / 'reference'
    folder.mkdir(parents=True)
    still = folder / 'frame-4500.jpg'
    still.write_bytes(b'confirmed frame')
    frame = {'sha256': sha256(still.read_bytes()).hexdigest(), 'kind': '원본 도입', 'text': '제품을 보여준다.'}
    (tmp_path / 'reference-story-observations.json').write_text(
        json.dumps({code: {'frames': {'4500': frame}}}), encoding='utf-8')

    result = reference_story(tmp_path, code, code)
    assert result['media'] is None
    assert result['markers'][0]['start'] == 4.5
    assert result['markers'][0]['frame'] == f'/api/post-preparations/{code}/reference-frames/4500.jpg'
    assert reference_frame(tmp_path, code, '4500') == still
    assert reference_frame(tmp_path, code, '4501') is None
    still.write_bytes(b'changed frame')
    assert not reference_story(tmp_path, code, code)['markers']

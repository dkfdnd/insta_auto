"""Read the script and render evidence already bound to a completed video."""
from difflib import SequenceMatcher
import math
import re
import unicodedata


SENTENCE_END = re.compile(r'''(?:(?<!\d)\.|\.(?!\d)|[!?。！？])+[’”'\"」』)]*(?=\s|$)|\n+''')
SCENE_ROLES = {
    'setup': re.compile(r'상황 설정|도입 맥락|비포|불편|고민|예상했다|손이 부족'),
    'demonstration': re.compile(r'시연|해결 동작|작동|점등|꺼짐에서 켜짐|펼치|제품 소개'),
    'result': re.compile(r'사용 결과|사용 후|생활 이득|결과|쓰임|넓어진|확장 완료'),
    'empathy': re.compile(r'공감|리액션|인물의 반응|안도|뿌듯'),
}
SCRIPT_ROLES = {
    'demonstration': re.compile(r'써봤어요|펼쳤더니|펼쳐봤|붙여봤|붙였더니|움직이니까|불이 켜졌|돌려서.{0,12}펼'),
    'result': re.compile(r'배로 넓어|수 있게 (?:됐|되)|(?:자리|공간)이 생겼|(?:도|고) 보이고|바로 보이|일도 없고|필요가 없'),
    'empathy': re.compile(r'(?:친구|아내|남편|엄마|동료|언니|아이).{0,54}(?:웃더라|웃었|좋아했|[있하]겠대|물어보더라)'),
}


def _normalized(text):
    return ''.join(char for char in unicodedata.normalize('NFKC', text).casefold() if char.isalnum())


def _sentences(script):
    offset = 0
    for stop in [end.end() for end in SENTENCE_END.finditer(script)] + [len(script)]:
        text = script[offset:stop].strip()
        offset = stop
        if text:
            yield text


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _caption_cues(plan):
    cues = [(cue, cue.get('start'), cue.get('end')) for cue in plan.get('cues', [])
            if isinstance(cue, dict) and isinstance(cue.get('text'), str) and _normalized(cue['text'])]
    if not cues or any(not _number(start) or not _number(end) or not 0 <= start < end
                       for _, start, end in cues):
        return []
    sync = {row.get('cue'): row for row in (plan.get('caption_sync') or {}).get('rows', []) if isinstance(row, dict)}
    corrected = [sync.get(cue.get('id'), {}) for cue, _, _ in cues]
    if all(_number(row.get('caption_start')) and row['caption_start'] >= 0
           and isinstance(row.get('text'), str) and _normalized(row['text']) == _normalized(cue['text'])
           for row, (cue, _, _) in zip(corrected, cues)):
        cues = [(cue, row['caption_start'], end + row['caption_start'] - start)
                for row, (cue, start, end) in zip(corrected, cues)]
    if any(cues[index][1] < cues[index-1][1] for index in range(1, len(cues))):
        return []
    return cues


def _line_times(lines, plan):
    parts = [_normalized(line) for line in lines]
    spoken = ''.join(parts)
    characters, cue_times = [], []
    for cue, start, end in _caption_cues(plan):
        text = _normalized(cue['text'])
        characters.append(text)
        cue_times.extend([(start, end)] * len(text))
    captioned = ''.join(characters)
    if not spoken or not captioned:
        return [{} for _ in lines]
    timing = {}
    if spoken == captioned:
        timing = dict(enumerate(cue_times))
    else:
        # Small display-only differences are common. Keep the actual cue times,
        # and withhold timestamps wherever the sentence boundaries do not match.
        match = SequenceMatcher(None, spoken, captioned, autojunk=False)
        if match.ratio() >= 0.98:
            timing = {a + i: cue_times[b + i] for a, b, size in match.get_matching_blocks() for i in range(size)}

    result = []
    position = 0
    for part in parts:
        end = position + len(part)
        aligned = [timing[index] for index in range(position, end) if index in timing]
        if (part and position in timing and end - 1 in timing and len(aligned) / len(part) >= 0.9):
            result.append({'start': timing[position][0], 'end': timing[end - 1][1]})
        else:
            result.append({})
        position = end
    return result


def _copy(text, limit=420):
    if (isinstance(text, str) and text.strip()
            and not re.search(r'(?:[A-Za-z]:[\\/]|file://|(?:^|[\s(])(?:data|local)/)', text)):
        return text.strip()[:limit]
    return ''


def _recorded_review(gate, qa):
    sha = qa.get('artifacts', {}).get('script', {}).get('sha256')
    if not sha or not gate or gate.get('stage') != 'script':
        return {}, {}, {}
    if any(not qa.get(key) or gate.get(key) != qa[key] for key in ('video_id', 'run_id')):
        return {}, {}, {}
    if not any(item.get('sha256') == sha for item in gate.get('outputs', {}).get('selected_script', [])):
        return {}, {}, {}
    answers = gate.get('answers', {})
    hook = answers.get('script_hook', {}).get('review', {})
    quality = answers.get('script_quality', {}).get('review', {})
    return (hook if hook.get('script_sha256') == sha else {},
            quality if quality.get('script_sha256') == sha else {}, answers)


def _review_excerpt(answers, field, pattern, alternate=None):
    text = answers.get(field, {}).get('answer', '')
    if not isinstance(text, str):
        return ''
    # The review can include internal filenames and seller metadata. Project
    # only short, readable statements about the product in this script.
    sentences = [_copy(line) for line in _sentences(text)
                 if not re.search(r'https?://|\.json|\.txt|\.mp4|\\|\d{7,}', line)]
    for candidate in (pattern, alternate):
        if candidate:
            match = next((line for line in sentences if re.search(candidate, line)), '')
            if match:
                return match[:300]
    return ''


def _scenes(plan):
    cuts = {cut.get('id'): cut for cut in plan.get('visual_cuts') or plan.get('beats', [])}
    for clip in plan.get('rendered_clips', []):
        cut = cuts.get(clip.get('beat_id')) or cuts.get(clip.get('parent_beat_id')) or {}
        start, duration = clip.get('start'), clip.get('duration')
        detail = _copy(cut.get('role') or cut.get('reason') or cut.get('text'), 240)
        if detail and _number(start) and _number(duration) and start >= 0 and duration > 0:
            yield {'start': start, 'end': start + duration, 'text': detail}


def _references(text, quote):
    return bool(isinstance(quote, str) and _normalized(quote) and _normalized(quote) in _normalized(text))


def build_story(script, qa, plan, gate):
    """Offer caption-based jumps and only the editorial record for these inputs."""
    lines = list(_sentences(script))
    hook, quality, answers = _recorded_review(gate, qa)
    psychological = quality.get('psych_hook', {})
    audience = quality.get('scores', {}).get('hook_3040', {})
    empathy = hook.get('empathy_review', {})
    opening = hook.get('opening_quote') or quality.get('opening_quote')
    if opening and (not lines or not _references(lines[0], opening)):
        hook, quality, psychological, audience, empathy = {}, {}, {}, {}, {}
    reason = _copy(hook.get('why_keep_watching') or psychological.get('opening_use') or audience.get('reason'))
    story = quality.get('story', {})
    scene_notes = list(_scenes(plan))
    rows = []
    for index, (line, time) in enumerate(zip(lines, _line_times(lines, plan))):
        scenes = [scene for scene in scene_notes if time and scene['start'] < time['end'] and scene['end'] > time['start']]
        primary = max(scenes, key=lambda scene: min(scene['end'], time['end']) - max(scene['start'], time['start']),
                      default=None)
        if index == 0 and scenes:
            primary = scenes[0]
        roles = []
        note = ''
        if index == 0:
            roles.append('opening')
        if _references(line, psychological.get('opening_quote')) and index != 0:
            roles.append('hook_setup')
        if re.search(r'댓글.{0,24}나도|나도.{0,18}(?:남겨|댓글)', line, flags=re.DOTALL):
            roles.append('cta' if index == len(lines) - 1 else 'middle_cta')
        if index != 0 and not any(role in roles for role in ('cta', 'middle_cta')):
            roles.extend(role for role, pattern in SCRIPT_ROLES.items() if pattern.search(line))
            if index == 1 and not roles and re.search(r'없|좁|모자|꽉 찰|미뤘|찾느라|어두우면|고민|꺼려|걱정', line):
                roles.append('setup')
            if primary and not roles:
                roles.extend(role for role, pattern in SCENE_ROLES.items()
                             if (role != 'setup' or index == 1) and pattern.search(primary['text'])
                             and not (role == 'demonstration' and re.search(r'시연.{0,4}(?:없|아니)', primary['text'])))
        if _references(line, empathy.get('quote')):
            if 'empathy' not in roles:
                roles.append('empathy')
            note = _copy(empathy.get('reason'))
        if index != 0 and not roles and _references(line, audience.get('quote')):
            roles.append('hook_payoff')
        if not roles and time:
            roles.append('caption')
        if primary:
            preferred = [SCENE_ROLES[role] for role in roles if role in SCENE_ROLES]
            primary = next((scene for scene in scenes if any(pattern.search(scene['text']) for pattern in preferred)), primary)
        rows.append({'text': line, **time, 'roles': roles, 'note': note,
                     'focus_scene': scenes.index(primary) if primary else None,
                     'scenes': [{'start': scene['start'], 'text': scene['text']} for scene in scenes]})
    qa_script = qa.get('checks', {}).get('script', {}).get('evidence', [])
    change = r'바꾸|바꿨|재구성|전개|장르|선택|상황으로|순서'
    return {'reason': reason, 'effect': _copy(psychological.get('effect'), 80),
            'source_facts': _review_excerpt(answers, 'script_facts', r'핵심|소구점|대본은|원고는|선택 대본|원작에서|원본에서',
                                            r'원작|원본|제품|형태|쓰임|기능|장면|동작|색조합|조절|확인했다|대조했다'),
            'change_note': (_review_excerpt(answers, 'script_variant', change)
                            or _review_excerpt(answers, 'script_three', change)),
            'story': {key: _copy(story.get(key)) for key in ('genre', 'people_and_direction', 'emotion_curve')},
            'weakness': _copy(hook.get('weakness_considered')),
            'qa_note': next((note for item in qa_script if (note := _copy(item.get('observation')))), ''),
            'lines': rows}

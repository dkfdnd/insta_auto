"""Three productions per reference: A follows the standard rules, B/C are free variants.

The free variants' axes are drawn with a real random source so the producer
cannot drift back to its own favourite format. Only the structural constraints
of the draw are checked here; the produced video still needs its own QA.
"""

from __future__ import annotations

import argparse
import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))
VARIANTS = ('A', 'B', 'C')
FREE_VARIANTS = ('B', 'C')
SEPARATOR = '.'  # Not in the Instagram shortcode alphabet (A-Z a-z 0-9 - _).
MIN_CHANGED_AXES = 3
MIN_PAIR_DIFFERENCE = 3

# The first option of each axis is the standard (A) production's value.
AXES = {
    'structure': ('구성', ['문제→해결 다섯 단계(기준편)', '비포/애프터', '리스트형(3가지)', '문제→해결 한 방',
                           '실험/검증형', '언박싱', '질문→정답 공개']),
    'length': ('길이', ['약 25~30초(기준편)', '7~12초 초단편', '15~20초', '35~45초']),
    'design': ('자막·썸네일 디자인', ['원모바일 POP 두 줄·십대 자막(기준편)', '장면 위 한 줄 대사형',
                                       '굵은 첫 제목형', '색·바탕 강조형']),
    'sfx': ('효과음', ['시작음만(기준편)', '본문 효과음 다수', '포인트에만 몇 개']),
    'cta': ('CTA', ["'나도' 한 문장(기준편)", "'나도'를 화면 문구로만", "'나도'를 다른 방식·위치로", 'CTA 없음']),
}
VISIBLE_AXES = {'structure', 'design'}
LEGACY_AXES = {
    **AXES,
    'narration': ('내레이션 방식', ['해요체 대화(기준편)', '반말 독백', '짧고 간결한 한두 문장',
                                    '낭독 톤(STYLE 지시) 변경']),
    'design': ('자막·썸네일 디자인', [AXES['design'][1][0], '다른 폰트·색·크기',
                                       '한 줄 썸네일', '키워드 강조형']),
    'rhythm': ('편집 리듬', ['정상 속도 몽타주(기준편)', '빠른 컷(0.5~1초)', '긴 원테이크', '반복 강조']),
}


def variant_id(code, variant):
    if variant not in VARIANTS:
        raise ValueError(f'Unknown production variant: {variant}')
    return f'{code}{SEPARATOR}{variant}'


def split(video_id):
    """Return (shortcode, variant or None) for a registry/gate/QA video ID."""
    code, sep, variant = str(video_id).rpartition(SEPARATOR)
    if sep and code and variant in VARIANTS:
        return code, variant
    return str(video_id), None


def is_free(video_id):
    return split(video_id)[1] in FREE_VARIANTS


def standard_values():
    return {axis: options[0] for axis, (_, options) in AXES.items()}


def _problems(variants, axes=AXES):
    problems = []
    visible = VISIBLE_AXES | ({'rhythm'} if 'rhythm' in axes else set())
    for variant in FREE_VARIANTS:
        choice = variants.get(variant)
        if not isinstance(choice, dict):
            problems.append(f'{variant}: draw is missing')
            continue
        for axis, value in choice.items():
            if axis not in axes or value not in axes[axis][1][1:]:
                problems.append(f'{variant}: {axis} must be a non-standard menu option')
        if len(choice) < MIN_CHANGED_AXES:
            problems.append(f'{variant}: needs at least {MIN_CHANGED_AXES} axes different from A')
        if not visible & set(choice):
            problems.append(f'{variant}: needs a visible axis ({", ".join(sorted(visible))})')
    if not problems:
        left, right = (variants[v] for v in FREE_VARIANTS)
        if sum(left.get(axis) != right.get(axis) for axis in axes) < MIN_PAIR_DIFFERENCE:
            problems.append(f'B and C must differ on at least {MIN_PAIR_DIFFERENCE} axes')
    return problems


def _draw_one(rng):
    count = rng.randint(MIN_CHANGED_AXES, MIN_CHANGED_AXES + 1)
    return {axis: rng.choice(AXES[axis][1][1:]) for axis in rng.sample(sorted(AXES), count)}


def draw(code, rng=None):
    """Draw B/C axes until every constraint holds. A always keeps the standard values."""
    rng = rng or random.SystemRandom()
    for attempt in range(1, 1001):
        variants = {variant: _draw_one(rng) for variant in FREE_VARIANTS}
        if not _problems(variants):
            return {'schema_version': 2, 'video_id': code, 'method': 'random.SystemRandom',
                    'drawn_at': datetime.now(KST).isoformat(), 'attempts': attempt,
                    'variants': variants, 'redraws': []}
    raise RuntimeError('Variant draw did not satisfy the constraints')


def redraw(data, variant, axis, reason, rng=None):
    """Replace one unsuitable option once, e.g. unboxing for an unpackaged product."""
    check(data, current=True)
    rng = rng or random.SystemRandom()
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError('Redraw needs the reason the drawn option does not fit this product')
    choice = data['variants'].get(variant)
    if choice is None or axis not in choice:
        raise ValueError(f'{variant} did not draw axis {axis}')
    if any(item['variant'] == variant and item['axis'] == axis for item in data['redraws']):
        raise ValueError(f'{variant} {axis} was already redrawn once')
    options = [value for value in AXES[axis][1][1:] if value != choice[axis]]
    rng.shuffle(options)
    for value in options:
        trial = {**data['variants'], variant: {**choice, axis: value}}
        if not _problems(trial):
            data['redraws'].append({'variant': variant, 'axis': axis, 'from': choice[axis], 'to': value,
                                    'reason': reason, 'at': datetime.now(KST).isoformat()})
            data['variants'] = trial
            return data
    raise ValueError(f'No other {axis} option keeps the variant constraints')


def check(data, code=None, variant=None, *, current=False):
    """Structural check of a draw record; raises with every problem found."""
    if not isinstance(data, dict) or data.get('schema_version') not in (1, 2) or not isinstance(data.get('variants'), dict):
        raise ValueError('Variant draw must be a versioned record from reference_variants draw')
    if data.get('method') != 'random.SystemRandom':
        raise ValueError('Variant axes must come from the random draw, not a hand-picked choice')
    if code is not None and data.get('video_id') != code:
        raise ValueError('Variant draw belongs to another reference')
    if variant is not None and variant not in data['variants']:
        raise ValueError(f'Variant draw has no {variant}')
    if not isinstance(data.get('redraws'), list):
        raise ValueError('Variant draw needs its redraw history')
    axes = LEGACY_AXES if data['schema_version'] == 1 and not current else AXES
    problems = _problems(data['variants'], axes)
    if problems:
        raise ValueError('Variant draw is invalid: ' + '; '.join(problems))
    return data


def describe(data):
    rows = {}
    for variant in FREE_VARIANTS:
        rows[variant] = {LEGACY_AXES[axis][0]: value for axis, value in data['variants'][variant].items()}
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description='Draw free-variant (B/C) axes for one reference')
    sub = parser.add_subparsers(dest='command', required=True)
    first = sub.add_parser('draw')
    first.add_argument('--video-id', required=True, help='Reference shortcode')
    first.add_argument('--output', type=Path, required=True)
    again = sub.add_parser('redraw')
    again.add_argument('--draw', type=Path, required=True)
    again.add_argument('--variant', required=True, choices=FREE_VARIANTS)
    again.add_argument('--axis', required=True, choices=sorted(AXES))
    again.add_argument('--reason', required=True)
    args = parser.parse_args(argv)
    if args.command == 'draw':
        if args.output.exists():
            raise SystemExit(f'{args.output} exists; keep the first draw and use redraw for one unsuitable axis')
        data = draw(args.video_id)
        path = args.output
    else:
        data = redraw(json.loads(args.draw.read_text('utf-8')), args.variant, args.axis, args.reason)
        path = args.draw
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', 'utf-8')
    print(json.dumps(describe(data), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

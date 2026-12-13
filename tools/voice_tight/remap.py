"""Remap an analyzed plan onto the tightened narration (user request 2026-11-10: remove breath/laugh/pauses)."""
import json, copy, hashlib, sys, pathlib
def load(cm_path):
    cm = json.load(open(cm_path, encoding='utf-8'))
    removed = cm['removed']
    def m(t):
        shift = 0.0
        for s, e in removed:
            if t >= e: shift += e - s
            elif t > s: return s - shift
        return t - shift
    return cm, m
def remap_plan(p, narration, cm_path):
    cm, m = load(cm_path)
    q = copy.deepcopy(p)
    data = pathlib.Path(narration).read_bytes()
    q['voice'] = {'id': 'arlo-tight-20261110', 'path': str(pathlib.Path(narration).resolve()), 'sha256': hashlib.sha256(data).hexdigest(), 'duration': round(cm['duration_out'], 6)}
    q['duration'] = round(cm['duration_out'], 2)
    for c in q['cues']:
        c['start'] = round(m(c['start']), 3); c['end'] = round(m(c['end']), 3)
    al = q.get('alignment')
    if isinstance(al, dict) and isinstance(al.get('words'), list):
        for w in al['words']:
            w['start'] = round(m(w['start']), 3); w['end'] = round(m(w['end']), 3)
        al.setdefault('transforms', []).append('user tight revision 2026-11-10: breath/laugh/pause removal on edited narration (cut-map)')
    q['pause_processing'] = dict(q['pause_processing'], user_tight_revision={'reason': '사용자 지시 2026-11-10: (달력과 같은 기준 퐁듀 적용) 들숨 1곳 제거, 무음·대본 리딩 뒤 쉬는 구간 다 자르기',
        'cut_map': str(pathlib.Path(cm_path).resolve()), 'cut_map_sha256': hashlib.sha256(pathlib.Path(cm_path).read_bytes()).hexdigest(),
        'input_narration': p['voice']['path'], 'input_sha256': p['voice']['sha256'], 'output_narration': q['voice']['path'], 'output_sha256': q['voice']['sha256'],
        'speech_speed_changed': False})
    return q, m

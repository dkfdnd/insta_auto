"""Tight pause/breath removal on an already short-pause-edited narration (user request 2026-11-10).

usage: tighten.py <in.wav> <out.wav> <cutmap.json> [manual a-b ...] [--keep a-b ...]
--keep (2026-11-12 타이어 3안): 숨 후보로 잡힌 낱말 첫 마찰음(예: '쓱'의 ㅆ)처럼 자르면 안 되는 입력 구간을 보존.
Removes every quiet run (< QUIET dB) longer than KEEP, every breath-like noisy low-level run that touches
quiet, and manual intervals; keeps KEEP seconds of the quiet at each joint. Writes a cut-map with
removed intervals (in input time) so cue times can be remapped.
"""
import sys, json, subprocess, numpy as np

src, dst, cm = sys.argv[1:4]
manual, keeps, _a = [], [], sys.argv[4:]
_i = 0
while _i < len(_a):
    if _a[_i] == '--keep':
        keeps.append(tuple(map(float, _a[_i + 1].split('-')))); _i += 2
    else:
        manual.append(tuple(map(float, _a[_i].split('-')))); _i += 1
SR, HOP = 24000, 0.01
QUIET, BREATH_DB, BREATH_Z, KEEP = -36.0, -26.0, 0.22, 0.05
x = np.frombuffer(subprocess.run(['ffmpeg', '-v', 'error', '-i', src, '-ac', '1', '-ar', str(SR), '-f', 's16le', '-'],
                                 capture_output=True).stdout, '<i2').astype(np.float64) / 32768
h = int(SR * HOP)
n = len(x) // h
db = np.array([20 * np.log10(np.sqrt(np.mean(x[i * h:(i + 1) * h] ** 2)) + 1e-9) for i in range(n)])
z = np.array([np.mean(np.abs(np.diff(np.sign(x[i * h:(i + 1) * h])))) / 2 for i in range(n)])
quiet = db < QUIET
noisy = (db < BREATH_DB) & (z > BREATH_Z) & ~quiet


def runs(mask):
    out, i = [], 0
    while i < len(mask):
        if mask[i]:
            j = i
            while j < len(mask) and mask[j]:
                j += 1
            out.append([i, j]); i = j
        else:
            i += 1
    return out


# breath = noisy low-level run >= 0.08s touching a quiet run of >= 0.03s on either side
rem = quiet.copy()
breaths = []
for a, b in runs(noisy):
    if b - a < 8:
        continue
    left = a >= 3 and quiet[a - 3:a].all()
    right = b + 3 <= n and quiet[b:b + 3].all()
    if left or right:
        rem[a:b] = True; breaths.append([a * HOP, b * HOP])
for a, b in manual:
    rem[int(a / HOP):int(b / HOP)] = True
for a, b in keeps:
    rem[int(a / HOP):int(b / HOP)] = False
    breaths = [r for r in breaths if r[1] <= a or r[0] >= b]
cuts = []
for a, b in runs(rem):
    if a == 0 or b >= n:  # keep head/tail handling simple: trim leading/trailing silence fully except KEEP
        pass
    length = (b - a) * HOP
    if length <= KEEP:
        continue
    k = KEEP / 2
    s, e = a * HOP + k, b * HOP - k
    if a == 0:
        s = 0.0; e = b * HOP - 0.02
    if b >= n:
        s = a * HOP + 0.15; e = n * HOP
    if e - s > 0.005:
        cuts.append([round(s, 3), round(e, 3)])
keep, t = [], 0.0
for s, e in cuts:
    if s > t:
        keep.append([t, s])
    t = e
if t < len(x) / SR:
    keep.append([t, len(x) / SR])
fade = int(SR * 0.004)
pieces = []
for s, e in keep:
    seg = x[int(s * SR):int(e * SR)].copy()
    if len(seg) > 2 * fade:
        seg[:fade] *= np.linspace(0, 1, fade); seg[-fade:] *= np.linspace(1, 0, fade)
    pieces.append(seg)
y = np.concatenate(pieces)
subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 's16le', '-ar', str(SR), '-ac', '1', '-i', '-', dst],
               input=(np.clip(y, -1, 1) * 32767).astype('<i2').tobytes(), check=True)
json.dump({'source': src, 'output': dst, 'params': {'quiet_db': QUIET, 'breath_db': BREATH_DB, 'breath_zcr': BREATH_Z, 'keep': KEEP, 'hop': HOP},
           'manual_removed': manual, 'manual_keep': keeps, 'breaths_detected': breaths, 'removed': cuts, 'kept': keep,
           'duration_in': len(x) / SR, 'duration_out': len(y) / SR}, open(cm, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print(json.dumps({'in': round(len(x) / SR, 2), 'out': round(len(y) / SR, 2), 'cuts': len(cuts), 'breaths': breaths}, ensure_ascii=False))

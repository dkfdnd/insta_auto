"""Measure the vertical centre of on-screen text in rendered frames (2026-11-11 text position rule).

Each pair is (frame with text, same picture without that text); rows whose difference is large belong to the text.
usage: measure_text_y.py out.json label:withA.mp4@t:withoutB(.mp4@t|.png) ...
"""
import sys, json, subprocess, numpy as np

W, H = 1080, 1920


def grab(spec):
    path, _, t = spec.partition('@')
    args = ['ffmpeg', '-v', 'error']
    if t:
        args += ['-ss', t]
    args += ['-i', path, '-frames:v', '1', '-vf', f'scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}',
             '-f', 'rawvideo', '-pix_fmt', 'gray', '-']
    return np.frombuffer(subprocess.run(args, capture_output=True, check=True).stdout, np.uint8).reshape(H, W).astype(float)


out = {}
for item in sys.argv[2:]:
    label, _, rest = item.partition(':')
    a, _, b = rest.partition('|')
    d = np.abs(grab(a) - grab(b))
    rows = (d > 40).mean(axis=1)
    if label.startswith('cap'):
        rows[1300:] = 0  # the comparison render still has its old caption down here
    hit = np.where(rows > 0.02)[0]
    # keep the largest cluster (gaps <= 40px join lines of one block)
    groups, cur = [], [hit[0]] if len(hit) else []
    for y in hit[1:]:
        if y - cur[-1] <= 40:
            cur.append(y)
        else:
            groups.append(cur); cur = [y]
    if cur:
        groups.append(cur)
    g = max(groups, key=lambda g: sum(rows[y] for y in g)) if groups else []
    out[label] = {'top': int(g[0]), 'bottom': int(g[-1]), 'center_y': float(round((g[0] + g[-1]) / 2, 1))} if g else None
    print(label, out[label])
json.dump(out, open(sys.argv[1], 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

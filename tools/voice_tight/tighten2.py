"""Held word-end vowel (말끝 늘어짐) and residual low-level gap trimming (user feedback 2026-11-11).

usage: tighten2.py <in.wav> <out.wav> <cutmap.json> [--words words.json] [--keep a-b ...] [--cut a-b ...]
--words: faster-whisper word list of <in.wav> ([{w,s,e}]). A residual gap is NOT cut when the word starting nearest
  after it (within 0.25s) begins with an obstruent (ㄱㄲㄷㄸㅂㅃㅅㅆㅈㅉㅊㅋㅌㅍㅎ): that silence/noise is the
  closure or frication of the next consonant (2026-11-12: 뜨면→들면, 딱 알겠→알게, 쓱→그윽 when cut).
  A gap with no word starting within 0.25s after it is inside a word (stop closure) and is also kept.
--keep a-b: input-time intervals where no cut is made (after a transcript check finds a changed word).
--cut a-b: input-time middle of a measured held vowel that the detector missed (e.g. a run broken by one
  frame just under HOLD_DB); give it only after a 10ms level/periodicity/flux trace, keeping HOLD_HEAD/HOLD_TAIL.
Runs AFTER tighten.py. Speech speed/pitch/level unchanged; only removes samples, 4ms fades at joints.

1. Held vowel: a run of loud (> HOLD_DB), periodic (> HOLD_PER), spectrally steady (flux < HOLD_FLUX) frames
   lasting >= HOLD_MIN that ends a syllable followed by a clear drop (word/phrase end). The middle of the run is
   removed so that HOLD_HEAD of the onset and HOLD_TAIL of the end (natural decay) remain.
2. Residual gap: a run of low (< GAP_DB) aperiodic (< GAP_PER) frames >= GAP_MIN that contains at least one
   near-silent frame (< GAP_FLOOR) — a pause filled with air/hum that tighten.py's -36dB rule left — is cut from
   its start to the end of the near-silent floor, leaving GAP_KEEP. Noise after the floor (next syllable's
   aspiration/fricative) and continuous consonant noise without a floor are kept.
"""
import sys, json, subprocess, numpy as np

SR, HOP, WIN = 24000, 0.01, 0.025
HOLD_DB, HOLD_PER, HOLD_FLUX, HOLD_MIN, HOLD_HEAD, HOLD_TAIL = -22.0, 0.45, 0.12, 0.17, 0.09, 0.05
DROP_DB, DROP_WIN, DROP_FLOOR = 8.0, 0.12, -32.0  # 2026-11-12: 10dB missed '보다 못해서'의 '서'(8.9dB)
LONG_LAG, LONG_FLUX = 8, 0.16  # vowel quality must stay the same over 80ms (excludes 면에·방을 sonorant chains)
GAP_DB, GAP_PER, GAP_FLOOR, GAP_MIN, GAP_KEEP = -24.0, 0.45, -34.0, 0.08, 0.03


def load(p):
    return np.frombuffer(subprocess.run(['ffmpeg', '-v', 'error', '-i', p, '-ac', '1', '-ar', str(SR), '-f', 's16le', '-'],
                                        capture_output=True, check=True).stdout, '<i2').astype(np.float64) / 32768


def features(x):
    h, w = int(SR * HOP), int(SR * WIN)
    n = len(x) // h
    db, per, spec = np.zeros(n), np.zeros(n), []
    win = np.hanning(w)
    lo, hi = int(SR / 400), int(SR / 70)
    for i in range(n):
        f = x[i * h:i * h + w]
        if len(f) < w:
            f = np.pad(f, (0, w - len(f)))
        db[i] = 20 * np.log10(np.sqrt(np.mean(f[:h] ** 2)) + 1e-9)
        g = f - f.mean()
        ac = np.correlate(g, g, 'full')[w - 1:]
        per[i] = ac[lo:hi].max() / ac[0] if ac[0] > 1e-9 else 0.0
        s = np.log(np.abs(np.fft.rfft(f * win, 512))[:200] + 1e-6)
        spec.append(s - s.mean())
    spec = np.array(spec)
    flux = np.zeros(n)
    for i in range(1, n):
        a, b = spec[i], spec[i - 1]
        flux[i] = 1 - np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9)
    lflux = np.full(n, np.nan)
    for i in range(n - LONG_LAG):
        a, b = spec[i], spec[i + LONG_LAG]
        lflux[i] = 1 - np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9)
    return db, per, flux, lflux


def runs(mask):
    out, i = [], 0
    while i < len(mask):
        if mask[i]:
            j = i
            while j < len(mask) and mask[j]:
                j += 1
            out.append((i, j)); i = j
        else:
            i += 1
    return out


def main():
    src, dst, cm = sys.argv[1:4]
    rest = sys.argv[4:]
    words, keeps, manual = [], [], []
    while rest:
        k = rest.pop(0)
        if k == '--words':
            words = json.load(open(rest.pop(0), encoding='utf-8'))
        elif k == '--keep':
            while rest and not rest[0].startswith('--'):
                keeps.append(tuple(map(float, rest.pop(0).split('-'))))
        elif k == '--cut':
            while rest and not rest[0].startswith('--'):
                manual.append(tuple(map(float, rest.pop(0).split('-'))))
    OBS = set('ㄱㄲㄷㄸㅂㅃㅅㅆㅈㅉㅊㅋㅌㅍㅎ')
    CHO = 'ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ'

    def next_word(t):
        best = None
        for w in words:
            txt = ''.join(ch for ch in w['w'] if '가' <= ch <= '힣')
            if txt and abs(w['s'] - t) <= 0.25 and (best is None or abs(w['s'] - t) < abs(best[0] - t)):
                best = (w['s'], txt)
        return best

    def protect(t, t0=None):
        if t0 is not None:
            mid = (t0 + t) / 2
            if any(w['s'] + 0.03 < mid < w['e'] - 0.03 for w in words):
                return 'inside_word'  # e.g. 바|퀴 closure (2026-11-12 monitor D02)
        w = next_word(t)
        if w is None:
            return 'inside_word'  # no word starts near the gap end: closure inside a word (e.g. 알겠더라)
        return 'before_obstruent' if CHO[(ord(w[1][0]) - 0xAC00) // 588] in OBS else None
    skipped = []
    x = load(src)
    db, per, flux, lflux = features(x)
    n = len(db)
    cuts, holds, gaps = [], [], []
    sflux = np.array([np.median(flux[max(0, i - 2):i + 3]) for i in range(n)])
    steady = (db > HOLD_DB) & (per > HOLD_PER) & (sflux < HOLD_FLUX)
    d = int(DROP_WIN / HOP)
    for a, b in runs(steady):
        if (b - a) * HOP < HOLD_MIN:
            continue
        lf = lflux[a:max(a + 1, b - LONG_LAG)]
        if np.nanmean(lf) >= LONG_FLUX:
            continue
        level = np.median(db[a:b])
        after = db[b:min(n, b + d)]
        if len(after) and (after.min() < level - DROP_DB or after.min() < DROP_FLOOR):  # syllable ends into a boundary
            s, e = a * HOP + HOLD_HEAD, b * HOP - HOLD_TAIL
            if e - s > 0.02:
                cuts.append((s, e)); holds.append([round(a * HOP, 2), round(b * HOP, 2)])
    low = (db < GAP_DB) & (per < GAP_PER)
    for a, b in runs(low):
        if a == 0 or b >= n or (b - a) * HOP < GAP_MIN or db[a:b].min() > GAP_FLOOR:
            continue
        floor = np.where(db[a:b] < GAP_FLOOR)[0]
        # cut only up to the end of the near-silent floor: noise after it may be the next syllable's
        # aspiration/fricative onset (ㅋ·ㅊ·ㅅ) and is kept.
        s, e = a * HOP + GAP_KEEP / 2, (a + floor[-1] + 1) * HOP - GAP_KEEP / 2
        why = protect(b * HOP, a * HOP) if words else None
        if why:
            skipped.append([round(a * HOP, 2), round(b * HOP, 2), why]); continue
        if e - s > 0.02:
            cuts.append((s, e)); gaps.append([round(a * HOP, 2), round(b * HOP, 2)])
    cuts = [(s0, e0) for s0, e0 in cuts if not any(s0 < kb and e0 > ka for ka, kb in keeps)]
    cuts += manual
    cuts.sort()
    merged = []
    for s, e in cuts:
        if merged and s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    keep, t = [], 0.0
    for s, e in merged:
        if s > t:
            keep.append([t, s])
        t = e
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
    rec = {'source': src, 'output': dst, 'stage': 'tighten2_held_vowel_and_residual_gap',
           'params': {'hold_db': HOLD_DB, 'hold_per': HOLD_PER, 'hold_flux': HOLD_FLUX, 'hold_min': HOLD_MIN,
                      'hold_head': HOLD_HEAD, 'long_lag': LONG_LAG, 'long_flux': LONG_FLUX, 'hold_tail': HOLD_TAIL, 'drop_db': DROP_DB, 'drop_floor': DROP_FLOOR, 'gap_db': GAP_DB,
                      'gap_per': GAP_PER, 'gap_floor': GAP_FLOOR, 'gap_min': GAP_MIN, 'gap_keep': GAP_KEEP},
           'held_vowels': holds, 'residual_gaps': gaps, 'gaps_kept': skipped, 'manual_keep': keeps, 'manual_cut': manual, 'words_used': bool(words),
           'removed': [[round(s, 3), round(e, 3)] for s, e in merged], 'kept': [[round(s, 3), round(e, 3)] for s, e in keep],
           'duration_in': round(len(x) / SR, 3), 'duration_out': round(len(y) / SR, 3), 'speech_speed_changed': False}
    json.dump(rec, open(cm, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(json.dumps({'in': rec['duration_in'], 'out': rec['duration_out'], 'held_vowels': holds, 'residual_gaps': gaps}, ensure_ascii=False))


if __name__ == '__main__':
    main()

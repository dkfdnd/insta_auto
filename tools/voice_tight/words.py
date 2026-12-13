import sys, json, subprocess, numpy as np
from faster_whisper import WhisperModel

path = sys.argv[1]
m = WhisperModel('large-v3', device='cpu', compute_type='int8')
segs, _ = m.transcribe(path, language='ko', word_timestamps=True, vad_filter=False)
words = []
for s in segs:
    for w in s.words:
        words.append((round(w.start, 2), round(w.end, 2), w.word.strip(), round(w.probability, 2)))
sr = 24000
x = np.frombuffer(subprocess.run(['ffmpeg', '-v', 'error', '-i', path, '-ac', '1', '-ar', str(sr), '-f', 's16le', '-'], capture_output=True).stdout, '<i2').astype(float) / 32768
hop = int(sr * 0.02)
rms = [20 * np.log10(np.sqrt(np.mean(x[i:i + hop] ** 2)) + 1e-9) for i in range(0, len(x) - hop, hop)]
# non-silent stretches (> -45 dB) that do not overlap any word
active, cur = [], None
for i, v in enumerate(rms):
    t = i * 0.02
    if v > -45:
        cur = [t, t + 0.02] if cur is None else [cur[0], t + 0.02]
    elif cur:
        active.append(cur); cur = None
if cur: active.append(cur)
def covered(a, b):
    return sum(max(0, min(b, we) - max(a, ws)) for ws, we, _, _ in words) / max(b - a, 1e-6)
print(json.dumps({'duration': len(x) / sr, 'words': words,
                  'unmatched_sound': [[round(a, 2), round(b, 2), round(max(rms[int(a / 0.02):int(b / 0.02)] or [-99]), 1)] for a, b in active if covered(a, b) < 0.3 and b - a >= 0.06],
                  'gaps': [[round(words[i][1], 2), round(words[i + 1][0], 2)] for i in range(len(words) - 1) if words[i + 1][0] - words[i][1] >= 0.12]}, ensure_ascii=False))

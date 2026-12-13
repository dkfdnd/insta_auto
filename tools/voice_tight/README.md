# 1·2안 음성 추가 정리 도구 (2026-11-10)

규칙 원본: docs/TTS_TRUNCATION_RECOVERY.md 「1·2안 추가 정리」.

- `tighten.py <편집음.wav> <out.wav> <cut-map.json> [수동 a-b ...]` — -36dB 미만 구간을 0.05s만 남기고 자르고 숨 후보를 함께 제거. 수동 구간(웃음·허밍 등, 입력 시각)도 잘라 cut-map에 기록. insta_auto `.venv`로 실행. `--keep a-b`(2026-11-12 타이어 3안): 숨 후보로 잡힌 낱말 첫 마찰음(예: '쓱'의 ㅆ)처럼 자르면 안 되는 입력 구간 보존.
- `words.py <wav>` — faster-whisper large-v3 단어 정렬 + 단어 밖 소리(`unmatched_sound`)·0.12s 이상 공백(`gaps`) 출력. **auto_capcut `.venv`**에서 실행(작업 폴더에 wave.py 그림자 주의).
- `remap.py` — Auto CapCut 계획(cues·alignment)을 cut-map으로 새 시간축에 옮기는 `remap_plan()` (1안 build_*_plan에서 import).
- `measure_text_y.py out.json label:글자있음@t|글자없음@t ...` — 렌더 프레임 차이로 자막·표지 문구 세로 중심 측정(자유편 글자 위치 규칙 확인용).
- `tighten2.py <tighten 결과.wav> <out.wav> <cut-map2.json>` — (2026-11-11) 말끝 늘어짐(어절 끝 모음이 같은 소리로 0.17s 이상 이어짐)을 앞 0.09s·끝 0.05s만 남기고 줄이고, 숨·바람이 섞여 남은 쉼을 0.03s로 자른다. 1·2·3안 모두 tighten.py 다음에 적용. 규칙 원본은 TTS_TRUNCATION_RECOVERY.md 「말끝 늘어짐·잔여 쉼 정리」. 적용 후 전사로 단어 보존 확인. `--keep a-b`(자르지 않을 입력 구간), `--cut a-b`(검출이 한 프레임 차이로 놓친 늘어짐을 10ms 측정 후 수동 지정, 2026-11-12 타이어 2안 '거예요').

# 한 PC 두 작업실

같은 PC를 두 사람이 번갈아 쓰면서 각자 기록을 따로 남기고, 바꾼 방식의 성과를 비교하는 규칙의 원본이다.

## 구조

- **같이 쓰는 것:** 코드·규칙 문서·웹 화면(`insta_auto`), 아침 수집 관측 폴더, 썸네일, 모델, 편집 도구.
- **따로 쓰는 것:** 기록 폴더(data) — 제작 원장, 게시 초안, 업로드 기록, 성과 기록, 설치 설정(계정·쿠팡·리틀리), 폰 연결, 변형 일지. 세션 기록도 작업실별 `local\SESSION.md`.
- 기존 사용자는 지금처럼 `insta_auto` 에서 실행하고 기록은 `insta_auto\data`, 서버는 8776이다. 작업실 표식이 없으면 아무것도 바뀌지 않는다.
- 두 번째 사람은 `insta_auto` 옆 작업실 폴더(예: `workroom_b`)에서 실행하고, 기록은 그 안의 `data`, 서버는 8777이다. 작업실 안의 `WORKROOM.md` 를 가장 먼저 읽는다.
- 작업실 사람의 폰이 다른 PC 에 USB 로 꽂혀 있으면 [PHONE_REMOTE_USB.md](PHONE_REMOTE_USB.md) 방식(SSH 터널, 포트 5038)을 쓴다. 기존 사용자의 무선 폰과 A 의 기본 adb 서버(5037)는 건드리지 않는다.

## 작업실 만들기와 표식

작업실 폴더 맨 위에 표식 `.hotpost-workroom.json` 을 둔다. 실행한 폴더에서 위로 올라가며 이 표식을 찾으면 기록 폴더가 작업실 data 로 바뀐다.

```json
{"label": "두 번째 작업실", "data_dir": "data", "settings": {}, "shared": {"models": true}}
```

- `label`: 화면 띠와 입구에 보이는 이름. `data_dir`: 표식 기준 기록 폴더.
- `settings`: 이 작업실에서만 바꾸는 설정 값(예: 후보 기준 숫자). `shared.models`: 모델을 기존 것과 같이 쓴다.
- 표식이 깨졌거나 `HOTPOST_DATA_DIR` 이 다른 폴더를 가리키면 실행을 거절한다(기존 data 로 흘러가지 않게).
- 기존 data 는 복사하지 않는다. 확인: 작업실에서 `.\hp workroom whoami`.

## `hp` 실행기와 번갈아 쓰기

- 작업실의 `hp.cmd` 는 공용 코드와 공용 `.venv` 파이썬으로 `python -m hotpost.<모듈>` 을 작업실 폴더에서 실행한다. 문서의 `python -m hotpost.X` 는 작업실에서 `.\hp X` 로 읽는다.
- 제작·음성 합성·업로드는 한 번에 한 사람만 한다. 시작 전에 상대 작업실 원장은 읽기만 해서 확인한다. 상대 data 에는 쓰지 않는다.

## 수집 공유

기존 오전 7시 수집은 그대로 둔다. 끝난 뒤 작업실에서 관측 폴더를 읽어 내 기록으로 다시 순위를 매긴다(`YYYYMMDD` 는 날짜).

```
.\hp daily_ranking --observations ..\insta_auto\data\browser-observations-YYYYMMDD --output .\data\ranking-YYYYMMDD\daily-report.json --publish
```

- 상품 확인 댓글(`collection_products configure`)·쿠키작업·피드참여는 작업실에서 하지 않는다. 원작 게시물에 댓글이 두 번 달리지 않게 하기 위해서다. 재랭킹 뒤 `.\hp collection_products list` 가 `[]` 인지 확인한다.
- 작업실 사람의 인스타·쿠팡·리틀리 로그인은 **전용 Chrome 프로필**에 둔다. 기존 프로필에 다른 계정을 로그인하지 않는다. 음성 합성용 Chrome 은 번갈아 쓴다.

## 규칙 덧씌움과 변형 일지

- 공용 규칙 문서는 고치지 않는다. 작업실 `rules\<단계>.md`(`source`·`script`·`voice`·`edit`·`deliver`)를 두면 그 작업실에서만 단계 관문의 "지금 읽을 지침" 끝에 붙고 SHA 로 결속된다. `script.md` 는 1안 집필 지시문 끝에도 붙는다. 자세한 것은 작업실 `rules\README.md`.
- 바꿀 때마다 변형 일지에 한 줄 남긴다. 영역은 `selection`(후보 기준)·`script`(대본)·`edit`(편집)·`post_copy`(게시 문구).

```
.\hp experiment_log add --area script --title "첫 문장을 질문형으로" --file rules\script.md
.\hp experiment_log list
.\hp experiment_log end W1
```

- **한 번에 하나.** 끝나지 않은 직전 변형 이후 게시돼 7일 값이 모인 영상이 5편 미만이면 `add` 가 거절한다. 꼭 필요하면 `--overlap-reason "이유"` 를 적는다. 그 기간에 만든 영상은 "변경 2개 겹침 — 원인 구분 불가"로 표시되고 성적표에서 빠진다.
- 영상은 시각으로 변형에 자동 귀속된다: 후보 = 원장의 첫 시작, 대본 = `script.begin.json` 의 시작 시각, 편집 = `edit.begin.json`(없으면 완료 시각), 게시 문구 = 모바일 업로드 작업 생성 시각(없으면 공유 시각). 일지에 없는 기간은 "기준(기존 방식)"이다.

## 입구 서버와 성과 비교

- 입구: 저장소 폴더에서 `python -m hotpost.workspace_hub`(기본 http://localhost:8780). 작업실 카드·서버 켜짐 상태·성과 비교 화면(`/compare`)을 보여 준다. 읽기만 하고 이 PC 에서만 열린다. 작업실은 포트로 나눈다(쿠키로 바꾸지 않는다).
- 작업실 목록은 Git 제외 `local/workspaces.json`(UTF-8). `data_dir` 는 이 파일 기준 상대 경로나 절대 경로. 고치면 다시 켤 필요 없이 바로 반영된다.

```json
{"workspaces": [
  {"id": "a", "label": "기존 작업실", "url": "http://localhost:8776", "data_dir": "../data"},
  {"id": "b", "label": "두 번째 작업실", "url": "http://localhost:8777", "data_dir": "../../workroom_b/data"}
]}
```

## 성과 판정 원칙

- **판정은 같은 계정 안에서 변형 전후 비교로만 한다.** 계정마다 팔로워가 달라 두 사람의 숫자를 그대로 맞대면 참고용일 뿐이다.
- 변형 성적표: 같은 계정·같은 영역에서 변형 그룹과 직전 그룹(직전 변형 또는 기준)의 7일 조회수 중앙값을 비교한다. 7일 값이 모인 영상이 5편 미만이면 "표본 부족 — 판단 금지", 5~9편은 "참고만", 10편 이상이면 직전 중앙값을 넘은 편수로 이항 검정(p<0.05 "유력", 아니면 "차이 불분명").
- 맞대결은 같은 원본의 1안끼리, 같은 날 올린다. 2·3안은 구성이 무작위로 뽑혀 서로 다를 수 있다. 승패는 계정 자체 평소 성과 대비 지수로 정한다.
- 새 계정은 영상 10편이 쌓일 때까지 **기존과 똑같이** 만든다. 이 기간이 그 계정의 기준선이다. 그 전에는 변형을 넣지 않는다.
- 성과는 하루 한 번 화면 글자를 읽으므로 변형 하나를 판정하는 데 2~3주가 걸린다.

# 터진 게시물의 공통 상태

이 문서는 신규 제작·중단 제작 재개·레퍼런스 현황이 함께 읽는 상태 계약이다. 실제 값은 각 PC의 Git 제외 `data/reference-status.json`에 둔다. 다른 PC의 로컬 상태가 자동 동기화된다고 가정하지 않는다. 수집 리포트, 기존 작업 기록, 완료 파일을 확인하지 않은 게시물을 `미제작`으로 단정하지 않는다.

세 스킬의 공유 원본은 저장소 `skills/hotpost-*/SKILL.md`이며, 각 PC의 Codex 스킬 폴더에 설치해 사용한다. 설치본이 바뀌어도 이 문서와 실제 원장의 상태가 우선한다.

## 식별·정렬

- `video_id`는 Instagram 원본 게시물의 **shortcode**로 고정한다. 매일 순위는 바뀔 수 있으므로 제작·재개 입력 ID가 아니다.
- 현재 제외 조건은 [오전 7시 선정](DAILY_RANKING.md)이 원본이다. 의류 카테고리는 현재 순위와 앞으로의 제작 대상에서 제외한다. 원장의 기존 완료본·편별 상태·QA·이력은 보존하며 제외를 완료 처리나 재개 승인으로 해석하지 않는다. 제외된 의류의 남은 B/C도 새로 시작하지 않는다.
- 레퍼런스당 3편(2026-11-04)의 각 편은 `SHORTCODE.A`(기준편), `SHORTCODE.B`, `SHORTCODE.C`(자유편)로 식별한다. `.`은 shortcode 문자에 없으므로 구분자로 쓴다.
- `python -m hotpost.reference_registry sync --report data/report.json --run-id <수집 run>`은 최신 비샘플 리포트의 핫 릴스를 원장에 합친다. 현재 [72시간 선정](DAILY_RANKING.md) 리포트는 **전체 기간의 현재 조회수/팔로워 점수** 내림차순이며, 완성 영상도 같은 순위에 남긴다. 동점은 조회수·게시 시각 내림차순, shortcode 순이다. 원장의 `reference.rank`가 전체 순위다. 과거 리포트의 날짜별 정렬과 `rank_in_published_date`는 당시 이력 조회용으로 보존한다. 축약 수치는 원문을 표시하고 근삿값으로 계산하며, 실제 누락값은 미확인으로 남긴다.
- sync는 원본·점수·판정만 갱신하고 제작 상태와 과거 항목을 보존한다. 최신 리포트에 없는 항목은 `in_latest_report=false`로 남긴다. `list`는 최신 후보, `list --all`은 보존 항목까지, `show <video_id>`는 한 게시물의 근거를 보여준다.

## 제작 상태

| 상태 | 의미 |
|---|---|
| `unknown` | 기존 작업·완료본 확인 전. 신규 제작 가능 판정이 아니다. |
| `not_started` | DB/작업 폴더/완료본 중복 검사를 근거로 미착수 확인. |
| `in_progress` | 한 편의 task/run과 서로 다른 제작자·읽기 전용 감시자 결속 후 진행. |
| `paused` | 사용자 중지 또는 명시적 일시 중단. 자동 해제 금지. |
| `blocked` | 실제 필수 단계 또는 품질/접근 보류. 진전 근거 없는 재호출 금지. |
| `completed` | 현재 최종 파일의 QA 근거와 SHA-256으로 완료 확인. 게시 완료를 뜻하지 않는다. |
| `discarded` | 사용자가 폐기를 지시한 영상(2026-11-16 도입). `--reason`에 사용자 지시를 남겨야 기록된다. 자료·이력은 보존하고 재개·재선정·감사하지 않으며, 미완료로 치지 않아 다른 영상의 시작을 막지 않는다. |
| `not_selected` | 사용자가 고르지 않아 만들지 않기로 한 편(2026-11-24 도입). 예: "이 레퍼런스는 3안만", "1·2안만", 다른 레퍼런스로 제작. 보류가 아니므로 미완료로 치지 않고 `--new-over-paused` 나열 대상도 아니다. 진짜 사용자 중지·기술 보류는 `paused`/`blocked`로 둔다. |

`not_selected` 전이: `not_started`·`paused` → `not_selected`만 허용하며 `--reason`에 사용자 선택 근거를 남겨야 한다. 다시 고르면 `not_selected` → `in_progress`(일반 시작 검사 그대로)로 시작하고, 사용자가 폐기를 지시하면 `discarded`로 간다. 그 밖의 전이는 거절한다.

상태 변경은 `python -m hotpost.reference_registry mark <video_id> --expected-state <현재값> --state <새값> --evidence <근거>`로 한다. 변경 전 `show`와 실제 작업 자료를 다시 확인한다. `in_progress`에는 task/run·서로 다른 제작자/감시자가 필요하고 다른 영상이 진행 중이면 거부한다. 다른 `paused/blocked` 영상이 있으면, 사용자가 현황을 보고 **기존 영상 재개 또는 새 영상**을 선택한 기록·이유와 `--new-over-paused <ID>`를 함께 남겨야 새 영상으로 전환할 수 있다. 나열할 ID는 `held [<시작할 ID>]`가 읽기 전용으로 보여 주며(`{"in_progress": [...], "held": [...]}`), `completed`·`discarded`·`not_selected`·의류 제외 레퍼런스는 포함하지 않는다. 기존 중단 상태·자료는 유지하고 병행 제작하지 않는다. `completed`는 현재 `in_progress` 영상에서만 허용하며 기록 시 `stage`를 마지막 단계 `deliver`로 맞춘다. 이전에 다른 값으로 남은 완료 편은 `normalize-stages`로 고친다(상태·QA·이력 불변, 원래 값은 `stage_normalized`에 보존). 완료 전환에는 `--qa-evidence <제작자 QA JSON>`과 `--final-sha256 <실제 MP4 SHA>`가 필수다. JSON은 [현재 파일 QA 기록](WORKFLOW.md#현재-파일에-결속한-제작자-qa-기록)의 task/run·제작자·항목별 근거를 담고 실제 영상·표지 파일의 해시와 일치해야 한다. 원장은 QA 기록과 영상·표지 해시를 함께 보존한다. 임의의 합격 문구·과거 후보 기록·상태값이나 SHA만으로 실제 QA를 대신하지 않는다. 기존 완료 이력은 보존하며 새 전환부터 검사한다.

### A/B/C 편별 상태

- `mark SHORTCODE.A/B/C ...`는 그 편의 상태를 `posts.<SHORTCODE>.variants.<A|B|C>`에 기록한다. 위의 상태 의미, task/run·서로 다른 제작자/감시자, 보류 근거, `completed`의 QA·SHA·단계 관문 요구는 편마다 그대로 적용한다. QA 기록과 단계 관문의 `video_id`도 `SHORTCODE.B`처럼 편 ID다.
- 첫 편 기록은 `not_started`로 감사된 레퍼런스에서만 시작하며, 그때 세 편이 `not_started`로 만들어진다. 이후 `mark SHORTCODE`(편 없이)는 거절한다. 이전 방식으로 시작·완료된 레퍼런스는 편 없이 그대로 다룬다.
- 레퍼런스의 `production`은 편별 상태에서 계산한다: `discarded`·`not_selected` 편은 빼고 계산하며 세 편 모두 폐기면 `discarded`, 빼는 편만 남고 하나라도 `not_selected`면 `not_selected`다. 남은 편이 모두 `completed`면 `completed`(예: A·B 완료 + C `not_selected`), 진행 중인 편이 있으면 `in_progress`, 아니면 `blocked`·`paused` 순, 모두 `not_started`면 `not_started`, 일부만 완료되고 다음 편이 시작 전이면 `in_progress`. 다른 레퍼런스와의 "한 번에 한 영상" 검사와 신규 선정은 이 값을 본다. 레퍼런스 요약 `stage`는 `completed`면 `deliver`, `not_started`·`discarded`·`not_selected`면 없음, 그 밖에는 집계 상태를 만든 첫 편의 `편:stage`(일부 완료 뒤 다음 편 시작 전이면 다음 미착수 편)다.
- 같은 레퍼런스의 다른 편이 진행 중이면 새 편을 시작할 수 없다. 다른 편이 `paused/blocked`이면 사용자의 선택을 `--new-over-paused SHORTCODE.B`처럼 편 ID로 기록해야 다음 편을 시작한다.
- 레퍼런스가 `completed`가 되면 기존 게시물 준비 화면은 A 기준편의 QA·영상 SHA를 그 레퍼런스의 완성본으로 읽는다. A가 완료되지 않았으면(`not_selected` 등) 처음 완료된 편을 읽는다. B·C를 게시물 준비 화면에서 따로 고르는 기능은 아직 없다.
- 리포트 동기화는 최신 순위에 다시 포함된 레퍼런스의 편별 상태·QA·이력도 그대로 보존한다. `production.variants_mode=true`인데 편별 상태가 없으면 원장 손상으로 확인한다. 손상된 원장을 보존하고, 이전 편별 스냅샷과 이후 실제 전환 이력·단계 근거를 대조해 원장 잠금 안에서 해당 항목만 복구한다. 집계 상태에서 편별 완료를 추정하지 않는다.

## 스킬이 읽는 순서

1. 현황 스킬은 `list --report <리포트>` 또는 `show <ID> --report <리포트>`로 최신 수집 결과를 메모리에만 합쳐 전체 우선순위와 제작 상태·근거를 **읽기 전용으로** 보여준다. 파일을 쓰는 `sync`는 현황 조회에 실행하지 않는다. 상태가 `unknown`이면 기존 작업/완료본 감사가 필요하다고 표시한다.
2. 신규 제작 스킬은 전체 순위 위에서부터 완료·폐기된 영상을 건너뛰어 첫 미착수 후보를 확인한다. 완료 영상은 다시 검사하지 않는다. `next --report <리포트>`는 `start / audit_history / review_existing / no_candidate`를 읽기 전용으로 반환한다. `in_progress/paused/blocked` 영상이 있으면 원래 편의 실제 진행과 보류 근거를 확인한다. 사용자 개입·중지 상태를 유지하고, 기술·품질 보류는 기존 승인과 실제 복구 근거로 같은 영상에서 재개 스킬을 적용한다. 다른 영상이 실제로 제작 중이면 기다린다. 새 영상 선택은 명시적인 한 편 원칙의 예외로 기록한다.
3. 재개 스킬은 사용자가 입력한 고정 `video_id`로 원장과 원래 task/run·인계·파일을 **실행 직전 다시** 확인한다. 완료 또는 미착수 영상을 재개로 처리하지 않는다.

원장은 인덱스이자 결정 기록이며 원본 영상·검색 로그·QA·DB를 대체하지 않는다. 기록이 서로 모순되면 제작을 시작하지 않고 원본 근거로 정정한다. 스킬 설치나 원장 sync는 현재 중지의 해제·수집·제작 실행이 아니다.

## 진행 중 영상의 보류 근거

진행 중 소스·대본·음성·편집·전달의 `mark ... --state blocked`에는 기존 검토 JSON의 `hold_review` 절 또는 직접 record를 `--hold-review`로 연결한다. `--evidence`는 기존 설명 문자열로 유지한다. record는 현재 `video_id/task_id/run_id`, 실제 `inputs`의 절대 `path/sha256/role`, 해당 입력을 가리키는 `input/location/observation` 근거를 포함한다. 품질 보류는 현재 원문 요구(`requirements`), 실제 구간 검토(`segments`), 시도 결과(`alternatives`: `ruled_out` 또는 `unavailable`), 메인의 `main_decision`을 연결한다. `viable/untried` 대안이 남으면 보류를 거절하므로 메인이 가능한 다음 행동을 실행한다. 소스 관문 완료나 별도 보고 파일은 요구하지 않는다.

접근·권한·필수 실행 불능은 `--block-kind access/permission/technical`과 실제 실패 입력(`role=failure`, `blocker` 근거)으로 구분한다. 이름만 바꾸어 품질 검사를 우회하지 않는다. 사용자 `paused` 중지는 즉시 존중한다. 검사 실패는 기존 상태를 자동 변경하지 않으며 `in_progress` 문자열이 실제 진행·담당자 생존을 뜻하지 않는다. 코드는 연결한 자료의 현재 바이트·식별자·필수 참조만 검사하고, 사실·의미·권한 진실과 실제 후속 행동은 메인이 원본과 실제 도구로 확인한다.

## 변경 충돌과 재개 조회

`sync`·`mark`와 일일 리포트의 원장 병합은 OS 파일 잠금 안에서 최신 원장을 읽고 상태 검사·원자 저장까지 수행한다. `revision`은 성공한 저장마다 증가하며, 기존 필드가 없는 원장은 0에서 시작한다. 라이브러리 호출은 `transaction(path)` 안에서 변경하거나 `load(path)`로 얻은 객체를 `save(path, registry)`에 전달한다. 오래된 읽기 결과, 같은 revision의 외부 파일 변경, 다른 경로의 객체는 저장할 수 없다. 직접 `json.loads`한 복제본을 저장하거나 상태 파일을 수동 덮어써 잠금을 우회하지 않는다. 잠금은 협력하는 쓰기 프로세스 사이의 충돌 보호이며 보안 샌드박스가 아니다.

`python -m hotpost.reference_registry --registry <원장> context <video_id>`는 고정 영상 ID·task/run·역할 결속·현재 단계·보류 사유·최근 근거 5개·QA 유효 범위와 다음 확인 행동을 읽기 전용 JSON으로 반환한다. 재개 직전 `show`와 함께 확인하고 연결된 원본 지침·실제 작업 자료를 다시 읽는다. 담당 이름은 실제 실행 관측이 아니므로 `worker_observation`은 미확인으로 남긴다. 실제 도구로 담당자와 감시자의 존재·반환을 별도 확인해야 하며, 조회 결과는 실행 권한을 부여하지 않는다. 완료된 에이전트 턴도 영상 완료를 증명하지 않는다.

변경 전 읽은 revision을 `mark ... --expected-revision <값>`에 함께 전달하면, 상태 문자열이 같아도 사이에 다른 변경이 있었을 때 거절한다. busy/충돌은 최신 자료를 다시 확인할 사유이며 무진전 자동 재시도나 중지 해제 사유가 아니다. `.lock` 파일은 재사용하는 OS 잠금 대상이므로 남아 있다는 사실만으로 실행 중이라고 판단하거나 지우지 않는다. 프로세스 종료 시 OS가 잠금을 해제한다. 기존 보류·완료 이력은 읽기만으로 갱신하지 않는다.

새 완료 전환의 QA는 WORKFLOW의 v2 입력 파일 결속과 [단계 관문](WORKFLOW.md#단계-관문) 기록을 요구한다. 완료 시 QA 기록의 경로·SHA를 원장에 남긴다. **완료 뒤에는 지침·QA·입력 파일이 바뀌어도 다시 검사하거나 완료를 풀지 않는다**(사용자 결정 2026-10-27). 실제 결함이 확인돼 사용자가 수정을 지시한 경우에만 그 영상을 다시 다룬다.

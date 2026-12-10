---
name: hotpost-new-production
description: Select and produce one new Hotpost video from the latest ranked, not-yet-made Instagram reference posts in insta_auto. Use for a new production request or the daily collection-to-top-post workflow; route a specifically paused video to the resume skill.
---

# 신규 영상 제작

신규 편집 계획에는 `docs/PRODUCTION_DELIVERY.md`의 `style-plan`으로 현재 표지/본문 기본값을 적용한다. 독립 원본 렌더를 그대로 공유하지 않고 같은 문서의 `finalize`로 광고·호환 형식·기술 검사를 거친 후보를 만든다. 최종 QA와 검토본/완료본 저장 구분은 `docs/WORKFLOW.md`, `docs/LOCAL_VIDEO_STORAGE.md`를 따른다.

대본·표지는 3040 여성 중 주제에 관심을 가질 시청자의 실제 생활 관심과 약점을 각각 검토한다. 화면은 자막 조각과 독립적인 주제 중심 시퀀스로 구성하며, 원본 다섯 개 존재와 별도로 실제 반복·전체 매력을 판단한다. 새 관문의 `script_hook.review`와 `edit_scenes.review` 결속은 WORKFLOW를 따른다.

제작 중 한 방법이 막히면 `docs/WORKFLOW.md`의 ‘한 영상의 진행과 보류’와 `docs/quality_progress_policy.md`를 적용해 남은 대안을 실제 실행한다. 소스의 구간·관련 맥락·배치를 대조하기 전에 특정 대사와 같은 동작의 부재를 영상 전체의 보류로 확대하지 않는다. 보류 제안을 받은 메인도 다음 행동의 책임을 유지한다. 음성 사용자 검토·승인 단계 없이 제작자 QA와 최종영상 제작·전달·완료 보고까지 진행한다. 별도 보관은 사용자가 명시 요청한 때만 docs/LOCAL_VIDEO_STORAGE.md 절차로 수행한다. 직접 청취하지 못한 한계는 기록하며, 피드백은 전달한 최종영상으로 받는다.

1. 현재 clone의 `AGENTS.md`, `docs/COLLABORATION.md`, `docs/WORKFLOW.md`, `docs/REFERENCE_STATUS.md`와 해당 단계별 원본을 실제로 읽는다. Git 제외 중지·인계와 기존 task/run을 확인한다. 이 스킬을 읽거나 설치한 사실은 운영 재개 승인이 아니다.
2. `docs/DAILY_RANKING.md`의 최근 72시간·현재 조회수/팔로워 리포트를 공통 원장에 `python -m hotpost.reference_registry --registry <원장> sync --report <리포트> --run-id <수집 run>`으로 합친다. `$hotpost-reference-status` 방식으로 전체 기간 점수순으로 ID·판정·제작 상태를 확인한다. 완성본도 성과 순위에는 유지하고 제작할 때만 건너뛴다. 사용자가 후보를 지정했으면 그 후보를, 아니면 `next --report <리포트>`의 결과에서 첫 적격 미제작을 확인하며 상위 3개로 탐색을 제한하지 않는다. `ddong.out` 대체 후보를 제작하라는 지시에는 [순위 밖 등록 및 3안 제작 규칙](../../docs/DAILY_RANKING.md#ddongout-일반-후보-0건일-때-대체-후보)을 적용한다. 오전 7시 예약은 후보 보고까지다. 완성·폐기(`discarded`) 영상은 고르지 않는다. 축약 수치는 근삿값으로 허용하며 성장 추적·좋아요/댓글·과거 평균·후속 조회를 선정 조건으로 추가하지 않는다. 오래된/과거 계약 리포트로 새 1위를 만들어내지 않는다. `unknown`은 기존 DB·작업/완료본을 감사해 `not_started` 또는 실제 상태로 확인하기 전에는 신규 대상으로 삼지 않는다.
3. 다른 영상이 `in_progress`면 새 제작을 시작하지 않는다. `paused/blocked` 영상이 있으면 원래 작업의 근거를 먼저 읽는다. 사용자 개입·중지는 새 재개 지시를 기다리고, 기술·품질 보류는 기존 승인 범위에서 복구 근거를 확인해 `$hotpost-resume-production`으로 같은 영상을 이어간다. 새 영상 선택은 기존 상태·자료를 보존한 채 명시 결정과 이유를 공통 원장에 기록하며 병행 제작하지 않는다. `--new-over-paused`로 나열할 보류 ID는 `held <시작할 ID>`로 확인한다.
4. **레퍼런스당 3편(2026-11-04).** 선정한 레퍼런스로 A 기준편과 B·C 자유편을 만든다. 먼저 `hotpost/writing/FREE_VARIANT_RULES.md`를 읽고 `python -m hotpost.reference_variants draw --video-id <SHORTCODE> --output <작업 폴더>/variant-draw.json`으로 자유편 축을 뽑는다. 소스는 한 번 모아 공유하고, A → B → C 순서로 한 편씩 아래 5단계를 끝까지 진행한다. 원장·단계 관문·최종 QA의 ID는 `SHORTCODE.A/B/C`다. 한 편이 막히면 공통 제작 지침에 따라 그 편을 먼저 복구한다. 계속 진행할 방법이 없으면 해당 편을 보류하고, 다음 편으로 건너가는 결정은 사용자에게 받는다. 사용자가 일부 편만 만들라고 고르면(예: "이 레퍼런스는 3안만") 고르지 않은 편은 `paused`가 아니라 `not_selected`(`--reason`에 사용자 선택)로 기록한다.
5. `not_started`로 확인된 최상위 적격 릴스 한 편을 고정 ID·선정 근거에 결속한다. 각 편(`SHORTCODE.A/B/C`)마다 전담 제작자와 별도 읽기 전용 감시자를 같은 task/run에 붙이고 원장 상태를 근거와 함께 갱신한다. 둘 중 하나를 붙이지 못하면 단독 제작하지 않는다. 소스·대본·음성·편집·전달은 단계마다 `python -m hotpost.stage_gate begin`으로 시작해 출력된 지침을 그때 다시 읽고, `end`로 답·근거·산출물을 남긴 뒤 다음 단계로 간다(`docs/WORKFLOW.md`의 단계 관문). 완료 처리에는 `--stage-gates`를 넘긴다. 이후 최종 QA·감시 보고서 독립 검증은 `docs/WORKFLOW.md`와 작업별 원본을 따른다. 다음 후보를 자동 시작하거나 실제 Instagram 게시를 하지 않는다.

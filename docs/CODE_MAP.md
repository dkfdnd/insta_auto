# 현재 코드 탐색 지도

작업별 규칙은 [WORKFLOW.md](WORKFLOW.md), 개발·검사는 [DEVELOPMENT.md](DEVELOPMENT.md)에서 확인한다. 필요한 모듈과 계약 테스트부터 읽는다.

| 기능 | 진입점 | 회귀 |
|---|---|---|
| 제작실 없는 게시용 서버 | hotpost/publication_server.py → account_registry_http.py, post_preparation_http.py | test_publication_accounts.py |
| 릴스 순위와 캐러셀 후보 화면 분리 | web/index.html, web/app.js → 기존 릴스 리포트, web/carousels.html/js → /api/carousel-candidates | test_publication_accounts.py |
| 계정 목록 Git 동기화 | hotpost/accounts.py, influencer_list.txt | test_account_git_sync.py |
| 게시물 초안·현재 완료본 조회 | hotpost/post_preparation.py, web/post-preparation.js | test_post_preparation.py, post_preparation.test.cjs |
| 기간 제한 없는 완성기록·게시물 준비 연결 | hotpost/post_preparation.py → publication_server.py의 /api/completed-posts, web/completed.html/js/css | test_publication_accounts.py, completed.test.cjs |
| 게시물별 명시 쿠팡 원링크 조회·스토어 등록·실제 상품 검증 | hotpost/coupang_onelink.py, post_coupang_link.py → post_preparation_http.py | test_coupang_onelink.py, test_publication_accounts.py, post_preparation.test.cjs |
| 본문·댓글·DM 준비 문구 | hotpost/post_preparation_content.py/json | test_post_preparation_content.py |
| 명시 썸네일 반영·AVC 전달·서버 간 실행권 | hotpost/post_thumbnail.py, post_media_rules.py | test_post_thumbnail.py, test_thumbnail_admission.py, test_post_media_rules.py |
| 독립 계획 스타일·광고 전달·검토본 보관 | hotpost/production_delivery.py, publication_export.py | test_production_delivery.py, test_publication_export.py |
| 대본의 의미 단위 자막 분할 | docs/CAPTION_SEGMENTATION.md → 별도 Auto CapCut의 core/caption_semantics.py, studio_timeline.py, studio_runner.py | Auto CapCut tests/test_caption_semantics.py 및 기존 분할·타이밍 검사 |
| 제작자 최종 QA 결속·입력 파일/규칙 변경 감지·완료 전환(완료 후 재검사 없음)·현재 영상/표지 저장 | hotpost/final_qa.py → reference_registry.py, publication_export.py | test_qa_input_binding.py, test_reference_registry.py, test_publication_export.py |
| 제작 단계 관문·단계별 필수 지침/질문/산출물 검사 | hotpost/stage_gate.py → docs/stage_contracts.json, reference_registry.py | test_stage_gate.py |
| 로컬 폰 제어·명시 게시 | hotpost/mobile_reels_cli.py → mobile_device.py, mobile_reels.py | test_mobile_reels.py |
| 모바일 업로드 스킬·기존 설정/공유 이력 읽기 점검 | skills/hotpost-mobile-upload/SKILL.md → scripts/preflight.py → installation_settings.read, 기존 SQLite 읽기 | test_mobile_upload_preflight.py |
| 여러 폰 등록·기기별 작업·중복 게시 방지·최초 페어링·재연결 | phone-pair.cmd, phone-reconnect.cmd → mobile_reels_cli --device/devices/configure/pair/connect, mobile_device.DeviceRegistry | test_mobile_reels.py |
| 다른 PC에 USB로 꽂은 폰(SSH 터널) | docs/PHONE_REMOTE_USB.md, 작업실 start-phone-tunnel.cmd → mobile_reels_cli configure --remote-usb, mobile_device.adb_args/ui_device | test_mobile_remote_usb.py |
| 대본 계약·3안·후킹·금지 표현 | hotpost/writing/RULES.md → contract.py, variants.py, hook_policy.py, script_style.py, pipeline.py | test_first_sentence_hook.py, test_writing_variants.py, test_internal_writing.py |
| Google AI Studio 편별 음성 · 전체 원고/요청/음원 영수증 검증 | hotpost/ai_studio_adapter.py → tools/ai_studio_browser.mjs | test_ai_studio_adapter.py, test_ai_studio_browser.cjs |
| 수집·분석·리포트(별도 실행 승인) | hotpost/cli.py → collectors/, storage.py, analyze.py, report.py | test_collection_control.py, hot_detection.test.cjs |
| 레퍼런스 순위·제작 상태 트랜잭션·revision·읽기 전용 재개 context·보류 ID 조회(held)·완료 stage 정규화 | hotpost/reference_registry.py → state_lock.py, data/reference-status.json | test_registry_transactions.py, test_reference_registry.py |
| 레퍼런스당 3편(A/B/C) 편 ID·편별 상태·자유편 축 무작위 뽑기·자유편 단계 계약 | hotpost/reference_variants.py → reference_registry.py, stage_gate.py, final_qa.py, docs/stage_contracts.json | test_reference_variants.py, test_stage_gate.py |
| 오전 7시 72시간 현재 수치 선정·축약 수치·다이소 본문/의류 카테고리/상품 없는 레시피 제외·상품 없음 의심 표시·완성본 건너뛰기 | hotpost/daily_ranking.py → categories.py, reference_registry.py, web/discovery/model.js | test_daily_ranking.py, discovery_model.test.cjs |
| 신규 적격 게시물의 댓글·DM 상품 확인 대기열·내 원링크 재사용·아침 공개 랜딩 확인(public_landing_verified) 기록과 업로드용 show 조회 | hotpost/collection_products.py → daily_ranking.publish, post_preparation.get; 실제 Chrome 수행은 DAILY_RANKING의 수집 담당 에이전트 | test_collection_products.py, test_daily_ranking.py |
| 설정 | hotpost/config.py, config.json, HOTPOST_* | 설정을 변경하는 기능의 계약 테스트 |
| 설치별 인스타·쿠팡 스토어 초기 설정 | web/setup.html/js/css → installation_http.py / installation_settings.py → publication_server, post_preparation.accounts, collection_products.config, monetization_store.automation | test_installation_settings.py, test_post_preparation.py, test_publication_accounts.py |
| 한 PC 두 작업실: 작업실 표식 찾기·data 묶기·`whoami` (표식 없으면 무동작) | hotpost/workroom.py → config.load_settings, publication_server의 작업실 띠·/api/workroom; 운영 규칙 docs/SHARED_PC.md | test_config_workroom.py, test_workroom_server.py |
| 변형 일지(add·list·end)·영역별 귀속·"한 번에 하나" 기본 검사 | hotpost/experiment_log.py → data/experiment-log.json, performance_summary.variation_guard; 작업실 규칙 덧씌움은 stage_gate.py, writing/contract.py | test_experiment_log.py, test_stage_gate.py, test_writing_overlay.py |
| 작업실 성과 요약(읽기 전용)·영상별 변형 귀속·변형 성적표 | hotpost/performance_summary.py → archive_performance.py, publication_performance.py, experiment_log.py | test_performance_summary.py, test_archive_performance.py |
| 작업실 입구(8780)·성과 비교 화면·맞대결 | hotpost/workspace_hub.py, workspace_hub_pages/ → local/workspaces.json, performance_summary.build_summary | test_workspace_hub.py |
| 지침 파일·경로 | tools/check_guidance.py, docs/guidance.json | .github/workflows/guidance.yml |

모든 Python 테스트는 tests/, JS 테스트도 tests/에 있다. 파일명은 저장소 기준이다.

## 보존 경로

기존 제작실·자동 제작·복구·수동 제품 실험의 상세 파일 연결은 [과거 코드 지도](CODE_MAP_LEGACY.md)에 그대로 보존한다. 새 기본 실행 경로로 사용하지 않는다. production.py/Studio API는 저장된 작업과 호출자가 있어 단순 미사용 추정으로 지우지 않는다. 구형 script_auto 집필 경로는 사용하지 않는다.

계정·게시용 화면이 남아 있다는 이유로 제작실·수집·예약을 함께 켜지 않는다. 기존 자료·현재 중지·다른 작업은 보존한다.

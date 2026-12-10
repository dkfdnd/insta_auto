# Hotpost 작업 안내

이 파일은 작업 진입점이다. 일회성 작업 기록이나 규칙 전문을 추가하지 않는다.

## 시작·재개 시

1. [협업 원본](docs/COLLABORATION.md)을 작업 시작, 세션 재개·컨텍스트 압축 후, 범위 확장, 사용자가 요청한 Git 변경 작업 직전에 실제로 다시 읽는다. 협업 절차의 단일 원본이며 최신 사용자 명시 지시가 우선한다.
2. `git status --short`와 관련 브랜치를 확인하고 기존 변경을 보존한다. [현재 작업 경계](docs/WORKFLOW.md)를 읽는다. 운영 이력이 필요하면 원래 clone의 Git 제외 `docs/HANDOFF.md`에서 해당 작업의 최신 절만 확인한다.
3. 아래 표로 필요한 규칙을 읽고 수정할 모듈·계약 테스트를 [코드 지도](docs/CODE_MAP.md)에서 찾는다. 파일이 없으면 원본 clone/최신 Git에서 확보하며 기억으로 대신하지 않는다.
4. 작업 범위·읽은 문서 SHA·기준 커밋·현재 단계·검증·미해결 사항을 Git 제외 `local/SESSION.md`에 남긴다. 재개 시 문서가 바뀌었으면 다시 읽는다.

## 항상 유지할 경계

- **vidIQ는 모든 작업에서 사용하지 않는다.** 플러그인·MCP·API·웹 기능을 통한 호출과 크레딧·토큰 사용을 모두 금지한다. 사용자가 지정한 YouTube 링크를 분석할 때는 기존 로그인 Chrome에서 원본 영상·자막·공개 정보를 확인하고, 접근이 막히면 확인하지 못한 범위를 기록한다.
- 사용자가 지시한 제작·수집·예약·복구·모델·폰 제어·실제 게시 중지는 새 명시 지시 없이 해제하지 않는다. 승인된 제작 중 발생한 기술·품질 보류는 [제작 진행과 보류](docs/WORKFLOW.md#한-영상의-진행과-보류)에 따라 같은 영상에서 복구한다. 문서/코드 정리는 운영 재개 승인이 아니다.
- 기존 제작실 UI/API/Studio 실행기는 **outdated / 참고용 보존**이다. 신규 기본 경로로 쓰거나 정리 목적으로 코드·데이터를 삭제/이동하지 않는다. 현재 게시용 경로는 `hotpost.publication_server`다.
- 영상은 한 편씩 준비부터 현재 파일에 결속한 최종 QA까지 완료한다. 실패/보류/중지는 완료가 아니며 다음 영상으로 자동 건너뛰지 않는다.
- 영상 시작·재개 시 [현재 작업 경계](docs/WORKFLOW.md)의 전담 제작자·별도 읽기 전용 감시자 결속과 완료 후 감시 Markdown 독립 검증을 확인한다.
- 신규 제작·중단 재개·레퍼런스 현황은 각각 저장소 `skills/hotpost-new-production`, `skills/hotpost-resume-production`, `skills/hotpost-reference-status`를 진입점으로 사용한다. 실제 규칙과 상태 계약은 WORKFLOW·REFERENCE_STATUS가 원본이다.
- `data/`, `local/`, `.runtime/`, 세션·쿠키·음성·모델·미디어·로컬 인계는 보존하고 커밋하지 않는다. 비밀값을 출력하지 않는다.
- 완성 영상과 썸네일을 별도 보관 폴더에 복사하는 저장은 사용자가 명시적으로 요청한 때만 [PC별 저장 규칙](docs/LOCAL_VIDEO_STORAGE.md)으로 수행한다.
- 브라우저·수집은 기존 로그인 Chrome 세션을 사용하며(Douyin 소스는 Ego Lite → Aside → Chrome 사원2의 기존 창 순서) [서비스별 프로필](docs/WORKFLOW.md#브라우저-프로필)을 먼저 확인한다. 사용자에게 링크를 줄 때는 [WORKFLOW](docs/WORKFLOW.md)의 검증된 Cloudflare HTTPS 전달 규칙을 따른다. 접근 차단을 우회하지 않는다.
- 신규 TTS는 기존 Chrome 사원2의 Google AI Studio를 사용한다. A·B는 Arlo, C는 여성 아나운서풍 음성을 적용한다. Auto CapCut은 버전 JSON·별도 프로세스 경계를 유지한다. 합성·쉼·들숨의 단일 원본은 TTS_TRUNCATION_RECOVERY.md이며 사용자 선택 대본을 임의 대체하지 않는다.

## 작업별 원본

| 작업 | 먼저 읽을 문서 |
|---|---|
| 집필·수정·대본 검사 | [writing/RULES.md](hotpost/writing/RULES.md) (A 기준편). 새 벤치마킹 대본의 후킹과 전개를 잡을 때 [레퍼런스 대본 위키](hotpost/writing/wiki/index.md)를 참고한다. |
| 소재별 후킹·대본 전개 축적 | [레퍼런스 대본 위키](hotpost/writing/wiki/index.md) |
| 레퍼런스당 3편·자유편(B·C) 제작과 축 뽑기 | [writing/FREE_VARIANT_RULES.md](hotpost/writing/FREE_VARIANT_RULES.md) |
| 소스 검색·검토·검색 기록 | [SOURCE_WORKFLOW.md](docs/SOURCE_WORKFLOW.md), [SOURCE_SEARCH_LOG.md](docs/SOURCE_SEARCH_LOG.md) |
| TTS 기본·밝은 톤·문장 쉼·이상 복구 | [TTS_TRUNCATION_RECOVERY.md](docs/TTS_TRUNCATION_RECOVERY.md) |
| 대본의 화면 자막 분할·수동 자막 수정 | [CAPTION_SEGMENTATION.md](docs/CAPTION_SEGMENTATION.md) |
| 편집·최종 QA·전달 | [WORKFLOW.md](docs/WORKFLOW.md), [editorial_montage_policy.md](docs/editorial_montage_policy.md) |
| 제작 단계 시작·끝(소스·대본·음성·편집·전달) | [WORKFLOW.md의 단계 관문](docs/WORKFLOW.md#단계-관문), [stage_contracts.json](docs/stage_contracts.json) |
| 영상 시작·완료·썸네일 완료 | [LOCAL_VIDEO_STORAGE.md](docs/LOCAL_VIDEO_STORAGE.md) + 원래 clone의 `local/VIDEO_STORAGE.md`, `local/video-storage.json` |
| 신규 제작 선정·중단 재개·레퍼런스 현황 | [REFERENCE_STATUS.md](docs/REFERENCE_STATUS.md), [WORKFLOW.md](docs/WORKFLOW.md) |
| 오전 7시 최근 72시간 수집·선정 | [DAILY_RANKING.md](docs/DAILY_RANKING.md) |
| 게시물 문구·썸네일 반영 | [POST_COPY_RULES.md](docs/POST_COPY_RULES.md), [게시물 준비 계약](docs/POST_PREPARATION_UI_20261022.md) |
| 폰 제어·게시·업로드 초기 로그인 | [hotpost-mobile-upload 스킬](skills/hotpost-mobile-upload/SKILL.md), 처음이면 [모바일 업로드 시작](docs/MOBILE_UPLOAD_START.md), [MOBILE_REELS_WIREGUARD.md](docs/MOBILE_REELS_WIREGUARD.md) |
| 폰 최초 연결·페어링·재연결 안내 | [PHONE_SETUP.md](docs/PHONE_SETUP.md), [MOBILE_REELS_WIREGUARD.md](docs/MOBILE_REELS_WIREGUARD.md)의 에이전트 지침 |
| 같은 PC 두 작업실·변형 일지·성과 비교 | [SHARED_PC.md](docs/SHARED_PC.md) |
| 개발 검증·지침 유지보수 | [DEVELOPMENT.md](docs/DEVELOPMENT.md) |

작업 기록은 규칙에 누적하지 않는다. 과거 AGENTS는 Git 이력에서만 조회하며 당시 실행 지시를 현재 승인으로 해석하지 않는다. 규칙 변경은 담당 원본을 수정하고 이 표의 연결과 검사를 함께 확인한다.

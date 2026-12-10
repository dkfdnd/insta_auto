"""설정. 환경변수 또는 config.json 으로 덮어쓸 수 있다.

우선순위: 환경변수 > 작업실 표식(.hotpost-workroom.json)의 settings > config.json > 기본값
작업실 표식이 있으면 data_dir 은 언제나 작업실 data 다(hotpost/workroom.py).
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field, asdict, fields
from pathlib import Path

from .workroom import find_workroom

ROOT = Path(__file__).resolve().parent.parent
# 작업실 표식에서만 채운다. config.json·환경변수·표식 settings 로는 바꾸지 않는다.
_WORKROOM_FIELDS = frozenset({"workroom_label", "workroom_model_dir"})


def sibling_project(primary: str, alternate: str, marker: str) -> Path:
    """Accept both repository names and established local checkout names."""
    for name in (primary, alternate):
        candidate = ROOT.parent / name
        if (candidate / marker).is_file():
            return candidate
    return ROOT.parent / primary


@dataclass
class Settings:
    # 입력
    influencer_file: Path = ROOT / "influencer_list.txt"

    # 저장 위치
    data_dir: Path = ROOT / "data"
    web_dir: Path = ROOT / "web"
    auto_capcut_root: Path = ROOT.parent / "auto_capcut"
    auto_capcut_python: Path = ROOT.parent / "auto_capcut" / ".venv" / (
        "Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    auto_capcut_timeout: int = 7200
    production_enabled: bool = False
    photo_production_enabled: bool = False  # 사진·캐러셀 영상 제작은 사용자 재승인 전까지 제외
    studio_auto_top_enabled: bool = False
    studio_auto_top_limit: int = 0  # 0 keeps the historical all-today selection
    studio_auto_start_date_kst: str = ''  # optional activation date; no backfill
    studio_daily_quality_enabled: bool = False  # opt-in, preserve existing/manual workflows
    studio_daily_quality_max_repairs: int = 3  # legacy config/history only; no quality stopping limit
    monetization_dm_initial_wait_seconds: int = 120
    monetization_dm_followup_wait_seconds: int = 120
    script_model: str = "gemini-3.6-flash"
    # Legacy config keys are retained for file compatibility, never contacted.
    studio_url: str = "http://127.0.0.1:18765"
    studio_root: Path = ROOT / 'data' / 'writing'
    studio_api_key_file: Path = ROOT / 'data' / 'writing' / 'unused-legacy-key'
    studio_timeout: int = 7200
    acquisition_min_views_per_follower: float = 1.8
    acquisition_min_views: int = 100_000
    acquisition_daily_limit: int = 5

    @property
    def production_dir(self) -> Path:
        return self.data_dir / "productions"

    # 수집
    ig_user: str = ""                 # 로그인에 사용할 인스타 아이디 (세션 파일 이름)
    collection_source: str = "browser"  # 로그인과 동일한 영속 브라우저 사용
    collect_posts_per_account: int = 5  # 탐색 최소 개수 (저장은 수집 시작 전 24시간으로 제한)
    collect_recovery_limit: int = 60   # 고정 게시물 포함 계정당 탐색 상한; 첫 수집도 과거 표본을 채우지 않음
    baseline_views_lookup_limit: int = 10  # 기준선의 누락 조회수 보강 요청 수
    recent_views_lookup_limit: int = 5  # 아직 핫이 아닌 최근 릴스도 순환 관측
    posts_per_account: int = 30       # DB에서 평소 성과 기준선 계산에 사용할 과거 게시물 수
    recent_days: int = 30             # 이 기간 밖의 게시물은 리포트에서 제외
    # 계정 사이에 일정하지 않은 간격을 두어 연속 요청과 오류 전파를 줄인다.
    # 기존 sleep_between_accounts는 하한으로 유지해 config.json/HOTPOST_* 호환성을 보존한다.
    sleep_between_accounts: float = 4.0
    sleep_between_accounts_max: float = 9.0
    sleep_after_error_min: float = 20.0
    sleep_after_error_max: float = 45.0
    views_lookup_limit: int = 5       # 계정당 조회수(media info)를 새로 조회할 릴스 수
    views_refresh_days: int = 14      # 이 일수보다 오래된 릴스는 이전 조회수 재사용
    hot_view_tracking_days: int = 14  # 터진 릴스는 게시일부터 이 기간까지 매일 조회수 추적
    hot_view_tracking_limit: int = 50 # 계정당 하루 최대 추적 릴스 수
    job_concurrency: int = 1         # 브라우저/OpenCLIP/Whisper 작업 기본 동시 실행 수
    cleanup_retention_days: int = 30 # 미보관 임시 파일 보관 기간
    cleanup_max_gb: float = 10.0     # 정리 판단용 최대 데이터 용량
    operational_log_max_mb: int = 10
    operational_log_backups: int = 3
    instagram_diagnostic_log_max_mb: int = 10
    download_thumbs: bool = True
    thumb_width: int = 640

    # 소스 영상 탐색 (선택 API 키는 환경변수 사용 권장)
    source_max_candidates: int = 40
    source_max_downloads: int = 20
    source_max_probe_downloads: int = 30  # 먼저 받아 검사한 뒤 상위 source_max_downloads만 ZIP에 포함
    source_max_attempts: int = 60      # 다운로드 실패 시 다음 후보로 보충하는 요청 상한
    source_probe_time_budget: int = 900  # 구 설정 호환용; 실행 제한·시간 배분에 사용하지 않음
    source_platform_probe_budget: int = 300  # 구 설정 호환용; 실행 제한·시간 배분에 사용하지 않음
    source_candidate_download_budget: int = 60  # 구 설정 호환용; 실행 제한·시간 배분에 사용하지 않음
    source_queries_per_platform: int = 6
    source_candidates_per_platform: int = 12
    source_refine_max_candidates: int = 12  # 검증된 후보 제목으로 한 차례 추가 탐색
    source_min_usable: int = 10        # 참고용 파일 수량 목표; 새 정책은 장면·사용 가능 길이로 완료 판단
    source_coverage_ratio: float = 1.25  # 음성/원본 길이 대비 편집 여유 분량
    source_default_duration: float = 30.0  # 음성·원본 길이 확인 전 임시 기준
    source_core_min_seconds: float = 4.0  # 검토된 핵심 장면의 최소 사용 가능 길이
    source_no_progress_rounds: int = 3  # 제작 가능 소스·필수 플랫폼·핵심 장면이 개선되지 않으면 중지
    source_collection_max_rounds: int = 12  # 구 설정 호환용; 실행 제한·시간 배분에 사용하지 않음
    source_collection_time_budget: int = 3600  # 구 설정 호환용; 실행 제한·시간 배분에 사용하지 않음
    source_tiktok_min_usable: int = 5  # TikTok 선호 목표; 다른 플랫폼의 충분한 소스로 완료 가능
    source_query_model_enabled: bool = True
    source_transcribe_reference: bool = True
    source_ytdlp_js_runtime: str = ""  # e.g. node:C:/Program Files/nodejs/node.exe
    source_long_video_max_seconds: int = 1800
    source_segment_seconds: int = 30
    source_match_mode: str = "functional"  # reviewed core function; color/minor design may differ
    source_max_file_mb: int = 200
    source_google_vision_api_key: str = ""
    source_pexels_api_key: str = ""
    source_browser_search: bool = True
    source_ego_binding: str = ""  # opt-in existing TaskSpace; empty preserves legacy backend
    source_browser_headless: bool = False
    source_browser_allow_same_window_tabs: bool = False  # explicit tab creation only
    source_browser_existing_window_only: bool = False  # never launch/restart/import cookies
    source_browser_frames: int = 2  # 대표 장면만 역이미지 검색해 반복 업로드를 줄임
    source_browser_captcha_wait: int = 60
    source_browser_search_interval: float = 10.0  # 같은 플랫폼 검색 시작 사이 최소 간격
    source_browser_navigation_timeout: int = 30  # 페이지 이동 제한(초), 검색 간격과 별개
    source_browser_result_timeout: int = 30  # 검색 결과 표시 제한(초)
    source_browser_block_cooldown: int = 600  # 429 휴식은 최대 10분; CAPTCHA/로그인은 인증 확인 전 재접근 금지
    source_browser_timeout: int = 360  # 구 설정 호환용; 실행 제한·시간 배분에 사용하지 않음
    source_download_idle_timeout: int = 120  # 마지막 유효 데이터 이후 무응답; 총 실행시간 아님
    source_worker_idle_timeout: int = 180  # 작업자 체크포인트의 유효 단계 진전 이후 무응답
    source_use_openclip: bool = True
    source_openclip_model: str = "ViT-B-32-quickgelu"
    source_openclip_pretrained: str = "openai"
    source_detect_text_overlays: bool = True
    transcript_model: str = "mlx-community/whisper-small-mlx-8bit"
    transcript_faster_whisper_model: str = "small"
    transcript_ocr_fps: float = 1.0

    # 분석
    hot_multiplier: float = 1.8       # 이 배수 이상이면 '터진 게시물'
    tier2_multiplier: float = 3.0
    tier3_multiplier: float = 5.0
    maturity_hours: float = 72.0      # 게시 후 이 시간까지는 반응이 덜 쌓였다고 보정
    min_peers_for_baseline: int = 4   # baseline 계산에 필요한 최소 비교 게시물 수
    min_engagement: int = 20          # 좋아요+댓글*5 가 이 값 미만이면 노이즈로 간주
    confirmation_min_peers: int = 8
    metric_freshness_hours: int = 30

    # 결과
    top_topics: int = 24

    # 작업실(같은 PC의 두 번째 사람). 표식이 없으면 빈 값이고 기존 동작 그대로다.
    workroom_label: str = ""
    workroom_model_dir: str = ""  # shared.models 일 때 저장소 기본 data/models (읽기 공유)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "hotpost.db"

    @property
    def report_path(self) -> Path:
        return self.data_dir / "report.json"

    @property
    def thumbs_dir(self) -> Path:
        return self.web_dir / "thumbs"

    @property
    def session_dir(self) -> Path:
        return self.data_dir / "sessions"

    @property
    def source_dir(self) -> Path:
        return self.data_dir / "source_jobs"

    @property
    def transcript_dir(self) -> Path:
        return self.data_dir / "transcripts"

    @property
    def editing_dir(self) -> Path:
        return self.data_dir / "editing_jobs"

    @property
    def source_browser_profile_dir(self) -> Path:
        return self.data_dir / "source_browser_profile"

    @property
    def source_browser_cookie_file(self) -> Path:
        """Playwright와 yt-dlp 사이에서만 공유하는 Netscape 쿠키 파일."""
        return self.data_dir / "source_browser_cookies.txt"

    @property
    def source_model_dir(self) -> Path:
        if self.workroom_model_dir:
            return Path(self.workroom_model_dir)
        return self.data_dir / "models"

    @property
    def source_tessdata_dir(self) -> Path:
        return self.source_model_dir / "tessdata"

    def to_dict(self) -> dict:
        d = asdict(self)
        return {k: (str(v) if isinstance(v, Path) else v) for k, v in d.items()}


def load_settings(*, create_dirs=True) -> Settings:
    s = Settings()
    cfg = ROOT / "config.json"
    if cfg.exists():
        with cfg.open(encoding="utf-8") as f:
            raw = json.load(f)
        for k, v in raw.items():
            if hasattr(s, k) and k not in _WORKROOM_FIELDS:
                cur = getattr(s, k)
                setattr(s, k, Path(v) if isinstance(cur, Path) else type(cur)(v))
    room = find_workroom()
    base_data_dir = s.data_dir
    if room is not None:
        _apply_workroom_settings(s, room)
    for k in list(vars(s)):
        if k in _WORKROOM_FIELDS:
            continue
        env = os.environ.get("HOTPOST_" + k.upper())
        if env is None and k == "ig_user":
            env = os.environ.get("IG_USER")
        if env is not None:
            cur = getattr(s, k)
            if isinstance(cur, bool):
                setattr(s, k, env.lower() in ("1", "true", "yes"))
            elif isinstance(cur, Path):
                setattr(s, k, Path(env))
            else:
                setattr(s, k, type(cur)(env))
    if room is not None:
        _bind_workroom(s, room, base_data_dir)
    if create_dirs:
        paths = [s.data_dir, s.thumbs_dir, s.session_dir, s.source_dir,
                 s.transcript_dir, s.editing_dir, s.source_browser_profile_dir]
        if not s.workroom_model_dir:  # 공유 모델 폴더는 만들거나 바꾸지 않는다
            paths += [s.source_model_dir, s.source_tessdata_dir]
        for path in paths:
            path.mkdir(parents=True, exist_ok=True)
    return s


def _apply_workroom_settings(s: Settings, room: dict) -> None:
    """표식 settings 는 수치·불리언·문자열 기준값만 받는다. 경로와 모르는 키는 거절한다."""
    names = {f.name for f in fields(Settings)} - _WORKROOM_FIELDS
    for k, v in room["settings"].items():
        if k not in names:
            raise RuntimeError(f"작업실 표식 settings 의 '{k}' 는 없는 설정이에요. 이름을 확인해 주세요.")
        cur = getattr(s, k)
        if isinstance(cur, Path):
            raise RuntimeError(f"작업실 표식 settings 에서는 폴더·파일 경로('{k}')를 바꿀 수 없어요.")
        if isinstance(cur, bool):
            ok = type(v) is bool
        elif isinstance(cur, int):
            ok = type(v) is int
        elif isinstance(cur, float):
            ok = type(v) in (int, float)
        elif isinstance(cur, str):
            ok = isinstance(v, str)
        else:
            ok = False
        if not ok:
            raise RuntimeError(f"작업실 표식 settings 의 '{k}' 값 형식이 기본값({type(cur).__name__})과 달라요.")
        setattr(s, k, type(cur)(v))


def _bind_workroom(s: Settings, room: dict, base_data_dir: Path) -> None:
    data = Path(room["data_dir"]).resolve()
    env = os.environ.get("HOTPOST_DATA_DIR")
    if env is not None and Path(env).resolve() != data:
        raise RuntimeError(f"환경변수 HOTPOST_DATA_DIR({Path(env).resolve()})가 작업실 data 폴더({data})와 달라요. "
                           "다른 작업실 기록에 쓰지 않도록 멈췄어요. 환경변수를 지우거나 같은 폴더로 맞춰 주세요.")
    # 저장소 폴더나 기본 data 폴더 안쪽(하위 폴더 포함)에 작업실 기록이 섞이지 않게 한다.
    for shared in (ROOT.resolve(), Path(base_data_dir).resolve()):
        if data == shared or shared in data.parents:
            raise RuntimeError(f"작업실 data 폴더({data})가 공용 폴더({shared}) 안에 있어요. "
                               "작업실 표식의 data_dir 을 저장소 밖의 작업실 폴더로 정해 주세요.")
    s.data_dir = data
    s.workroom_label = room["label"]
    if room["shared"].get("models"):
        s.workroom_model_dir = str(Path(base_data_dir) / "models")

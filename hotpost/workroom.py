"""작업실 표식(.hotpost-workroom.json)을 찾는다.

같은 PC에서 코드와 규칙은 같이 쓰고 기록 폴더(data)만 사람별로 나눌 때 쓴다.
표식이 없으면 아무 일도 하지 않는다. 표식이 있는데 잘못됐으면 기존 data 로
흘러가지 않도록 예외를 던진다.

config 가 이 모듈을 import 하므로 다른 hotpost 모듈을 맨 위에서 import 하지 않는다.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

MARKER = ".hotpost-workroom.json"
_KEYS = {"label", "data_dir", "settings", "shared"}
_SHARED_KEYS = {"models"}


class WorkroomError(RuntimeError):
    """작업실 표식이 잘못됐다. ValueError 처리에 섞여 조용히 넘어가지 않게 RuntimeError 로 둔다."""


def find_workroom(start=None):
    """start(기본 현재 폴더)에서 위로 올라가며 작업실 표식을 찾는다. 없으면 None."""
    here = Path(start if start is not None else Path.cwd()).resolve()
    for folder in (here, *here.parents):
        marker = folder / MARKER
        if marker.exists():
            return _read(marker)
    return None


def _read(marker: Path) -> dict:
    where = f"작업실 표식({marker})"
    if not marker.is_file():
        raise WorkroomError(f"{where}이 파일이 아니에요. 표식을 확인해 주세요.")
    try:
        raw = json.loads(marker.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise WorkroomError(f"{where}을 읽지 못했어요. JSON 형식을 확인해 주세요: {error}") from error
    if not isinstance(raw, dict):
        raise WorkroomError(f"{where}은 {{ }} 로 감싼 JSON 이어야 해요.")
    unknown = sorted(set(raw) - _KEYS)
    if unknown:
        raise WorkroomError(f"{where}에 모르는 항목이 있어요: {', '.join(unknown)}")
    label = raw.get("label")
    if not isinstance(label, str) or not label.strip():
        raise WorkroomError(f"{where}에 작업실 이름(label)을 글자로 적어 주세요.")
    data_dir = raw.get("data_dir", "data")
    if not isinstance(data_dir, str) or not data_dir.strip():
        raise WorkroomError(f"{where}의 data_dir 은 폴더 이름 글자여야 해요.")
    settings = raw.get("settings", {})
    if not isinstance(settings, dict):
        raise WorkroomError(f"{where}의 settings 는 {{ }} 묶음이어야 해요.")
    shared = raw.get("shared", {})
    if not isinstance(shared, dict):
        raise WorkroomError(f"{where}의 shared 는 {{ }} 묶음이어야 해요.")
    unknown = sorted(set(shared) - _SHARED_KEYS)
    if unknown:
        raise WorkroomError(f"{where}의 shared 에 모르는 항목이 있어요: {', '.join(unknown)}")
    if any(type(value) is not bool for value in shared.values()):
        raise WorkroomError(f"{where}의 shared 값은 true 또는 false 여야 해요.")
    root = marker.parent
    return {"root": root, "label": label.strip(), "data_dir": (root / data_dir).resolve(),
            "settings": dict(settings), "shared": dict(shared)}


def whoami() -> dict:
    from .config import load_settings  # 실행 시점에만 읽어 순환 import 를 피한다
    room = find_workroom()
    settings = load_settings(create_dirs=False)
    if room is None:
        return {"workroom": False, "label": "기본 작업실(저장소 data)", "data_dir": str(settings.data_dir)}
    return {"workroom": True, "label": room["label"], "root": str(room["root"]),
            "data_dir": str(settings.data_dir)}


def main(argv=None):
    parser = argparse.ArgumentParser(description="지금 어느 작업실에서 실행 중인지 보여 준다.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("whoami", help="작업실 이름·작업실 폴더·data 폴더를 JSON 한 줄로 출력")
    parser.parse_args(argv)
    try:
        result = whoami()
    except (RuntimeError, ValueError) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())

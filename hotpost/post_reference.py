"""Resolve the stored original reel associated with a publication record."""

import re
from urllib.parse import urlsplit

REEL_ID = r"[A-Za-z0-9_-]{11}"


def instagram_reel_id(url):
    if not isinstance(url, str):
        return None
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    if parsed.scheme != "https" or parsed.netloc not in {"www.instagram.com", "instagram.com"}:
        return None
    match = re.fullmatch(rf"/(?:[A-Za-z0-9_.]+/)?reels?/({REEL_ID})/?", parsed.path)
    return match[1] if match else None


def original_video(root, code):
    """Read only explicitly named reference files under this reel's production folder."""
    if not re.fullmatch(REEL_ID, code):
        return None
    root = root.resolve()
    folders = sorted(root.glob(f"new-production-*/{code}/reference"), reverse=True)
    folders.append(root / "post-preparations" / code / "reference")
    for folder in folders:
        for name in ("ref.mp4", "reference.mp4", "original.mp4"):
            try:
                path = (folder / name).resolve(strict=True)
                if path.parent == folder and path.is_file() and path.stat().st_size:
                    return path
            except (OSError, ValueError, RuntimeError):
                continue
    return None


def original_post_url(root, code):
    path = root / "reference-status.json"
    if not path.is_file():
        return None
    from .reference_registry import load

    post = load(path)["posts"].get(code, {})
    url = post.get("reference", {}).get("url")
    return f"https://www.instagram.com/reel/{code}/" if instagram_reel_id(url) == code else None

"""Opening observations of exact archived reference reels for story review."""
from functools import lru_cache
import json
import re

from .final_qa import digest
from .post_reference import original_post_url, original_video
from .story_review import _copy, _number

REFERENCE_FRAME_ROUTE = re.compile(r'/api/post-preparations/([A-Za-z0-9_-]{11})/reference-frames/(\d{1,6})\.jpg')

@lru_cache(maxsize=128)
def _media_digest(path, size, modified_ns):
    return digest(path)


def _observation(root, code):
    path = root / 'reference-story-observations.json'
    try:
        if path.stat().st_size <= 1024 * 1024:
            record = json.loads(path.read_text('utf-8-sig')).get(code, {})
            if isinstance(record, dict):
                return record
    except (OSError, ValueError, AttributeError):
        pass
    return {}


def reference_frame(root, code, millis):
    route = f'/api/post-preparations/{code}/reference-frames/{millis}.jpg'
    if not REFERENCE_FRAME_ROUTE.fullmatch(route):
        return None
    frames = _observation(root, code).get('frames', {})
    frame = frames.get(millis) if isinstance(frames, dict) else None
    if not isinstance(frame, dict):
        return None
    parent = root.resolve() / 'post-preparations' / code / 'reference'
    try:
        path = (parent / f'frame-{millis}.jpg').resolve(strict=True)
        if path.parent == parent and path.is_file():
            info = path.stat()
            if 0 < info.st_size <= 1024 * 1024 and _media_digest(path, info.st_size, info.st_mtime_ns) == frame.get('sha256'):
                return path
    except (OSError, ValueError, RuntimeError):
        pass
    return None


def reference_story(root, code, review_id, script_sha=None, video_sha=None):
    path = original_video(root, code)
    url = original_post_url(root, code)
    record = _observation(root, code)
    if not path and not url and not record:
        return None
    markers = []
    if path and record.get('sha256'):
        try:
            stat = path.stat()
            if _media_digest(path, stat.st_size, stat.st_mtime_ns) == record['sha256']:
                for marker in record.get('markers', []):
                    start = marker.get('start')
                    kind, text = _copy(marker.get('kind'), 44), _copy(marker.get('text'), 240)
                    if _number(start) and start >= 0 and kind and text:
                        markers.append({'start': start, 'kind': kind, 'text': text,
                                        'quote': _copy(marker.get('quote'), 140)})
        except (OSError, TypeError, AttributeError):
            markers.clear()
    if not path and isinstance(record.get('frames'), dict):
        for millis, frame in record['frames'].items():
            if reference_frame(root, code, millis):
                kind, text = _copy(frame.get('kind'), 44), _copy(frame.get('text'), 240)
                if kind and text:
                    markers.append({'start': int(millis) / 1000, 'kind': kind, 'text': text,
                                    'quote': _copy(frame.get('quote'), 140),
                                    'frame': f'/api/post-preparations/{code}/reference-frames/{millis}.jpg'})
        markers.sort(key=lambda marker: marker['start'])
    edition = record.get('editions', {}).get(review_id, {})
    adaptation = {}
    if script_sha and edition.get('script_sha256') == script_sha:
        adaptation = {key: _copy(edition.get(key), 260) for key in ('kept', 'changed', 'reason')}
        marker = edition.get('demo', {})
        if (video_sha and video_sha == edition.get('video_sha256') and _number(marker.get('start'))
                and marker['start'] >= 0 and _copy(marker.get('text'), 160)):
            adaptation['demo'] = {'start': marker['start'], 'text': _copy(marker['text'], 160)}
    return {'media': f'/api/post-preparations/{code}/media/reference' if path else None,
            'url': url, 'embed': url + 'embed/' if url and not path and not markers else None,
            'markers': markers, 'analysis': _copy(record.get('analysis'), 360),
            'adaptation': adaptation}

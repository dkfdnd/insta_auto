"""Rank one existing-Chrome snapshot of the last 72 hours; no growth tracking."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import re
import time

from .categories import is_clothing

MODE = 'views_per_follower_72h'
WINDOW = 72 * 3600
KST = timezone(timedelta(hours=9))
# User decision 2026-10-27: reels whose post body mentions Daiso are excluded from the 7 AM ranking.
# User decision 2026-11-25: group-buy posts ("공동구매") are excluded too. "공구" alone also means
# tools, so only group-buy wording or a dated sale opening counts; tool posts stay candidates.
GROUP_BUY = re.compile(
    r'공동\s*구매'
    r'|공구(?:중|\s+중(?=\s|$|[.!?,]|이에요|입니다)|\s*(?:예고|오픈|open|마감|기간|일정|진행|찬스|알림|최저가|특가)|는\s*(?:오늘|내일))'
    r'|(?:이번|첫|최저가|앵콜|\d+\s*차)\s*공구(?!\s*(?:상자|함|통|세트|박스|정리|벨트))'
    r'|\d+\s*차\s*(?:(?:오늘|내일)\s*)?오픈'
    r'|(?:\d{1,2}\s*월\s*\d{1,2}\s*일|\d{1,2}/\d{1,2}|(?:오전|오후|낮|밤)\s*\d{1,2}\s*시)'
    r'[^.!?]{0,40}?(?:오픈(?!\s*(?:형|런|키친|랙|선반|박스|주방))|(?<![a-z])open(?![a-z]))', re.I)
EXCLUDED_TOPICS = {'daiso': re.compile(r'다이소|daiso', re.I), 'group_buy': GROUP_BUY}
# User decision 2026-11-11: English-language channels are not used as references.
LANGUAGE_EXCLUSIONS = ('english',)
# User decision 2026-11-24 (improvement 11): candidates with nothing to sell (recipes) are not
# production candidates. Conservative: only clear recipes without any product/purchase signal are
# excluded; a weaker recipe hint without product signals is flagged for review only.
PRODUCT_EXCLUSIONS = ('no_product_recipe',)
NO_PRODUCT_FLAG = 'product_check:no_product_suspect'
RECIPE_SIGNALS = {
    'recipe': r'레시피|recipe',
    'how_to_make': r'만드는\s*(?:법|방법)|조리\s*법|만들어\s*(?:보세요|드세요|먹어|봤|먹으)|만드세요',
    'special_sauce': r'특제\s*소스|소스\s*비법|비법\s*소스',
    'cooking_tag': r'#[\w가-힣]*(?:요리|레시피|만들기|홈파티음식|집밥)',
}
WEAK_RECIPE_SIGNALS = {'ingredient': r'재료', 'seasoning': r'양념|소스'}
PRODUCT_SIGNALS = {
    'profile_link': r'프로필\s*(?:링크|에서|바로가기)|링크\s*[<\[(]?\s*\d+',
    'coupang': r'쿠팡|coupang',
    'product_word': r'제품|상품|구매|구입|판매|주문|사용템|아이템|살림템|꿀템|키트',
    'price': r'가격|할인|특가|최저가|품절|한정\s*수량|\d[\d,.]*\s*(?:천|만)?\s*원',
    'feature_list': r'[✔✅☑]',
    'info_request': r'정보',
}
EXCLUSION_LABELS = {'clothing': '의류 카테고리 제외', 'english': '영어 채널 제외', 'daiso': '다이소 주제 제외',
                    'group_buy': '공동구매 제외',
                    'no_product_recipe': '상품 없는 레시피 제외'}
# Product check states that prove a real product exists; such posts are never excluded as no-product.
PRODUCT_FOUND_STATES = ('product_verified', 'link_reserved', 'completed', 'public_landing_verified')


def product_signals(caption, product_status=None):
    """Classify a post body as a sellable-product post, a clear recipe, or a review flag.

    Returns verdict 'exclude' only for clear recipes (two or more distinct recipe signals)
    with no product/purchase signal and no product found by the product check.
    """
    body = post_body(caption)
    found = lambda table: sorted(name for name, pattern in table.items() if re.search(pattern, body, re.I))
    recipe, weak, product = found(RECIPE_SIGNALS), found(WEAK_RECIPE_SIGNALS), found(PRODUCT_SIGNALS)
    verdict = None
    if product_status in PRODUCT_FOUND_STATES or product:
        verdict = None
    elif len(recipe) >= 2:
        verdict = 'exclude'
    elif recipe or len(weak) >= 2:
        verdict = 'flag'
    return {'verdict': verdict, 'recipe': recipe + weak, 'product': product,
            'product_check': product_status}


def is_english_body(body):
    """A post body written in English: Latin words and no Hangul, ignoring tags/mentions/links."""
    text = re.sub(r'https?://\S+|[#@][\w.가-힣]+', ' ', body)
    return not re.search(r'[가-힣ㄱ-ㅎㅏ-ㅣ]', text) and len(re.findall(r'[A-Za-z]', text)) >= 10


def post_body(caption):
    """Body text (with hashtags) from the collected panel text, without the header or comments.

    Panel text is: account, audio, 팔로우, account, NBSP, [수정됨, •,] age, body..., then
    comments as commenter, NBSP, age, text. Unrecognized layouts fall back to the whole text.
    """
    lines = caption.split('\n')
    if '\xa0' not in lines:
        return caption
    start = lines.index('\xa0') + 1
    while start < len(lines) and lines[start] in ('수정됨', '•'):
        start += 1
    start += 1  # age, e.g. "2일"
    end = next((i for i in range(start, len(lines) - 1) if lines[i + 1] == '\xa0'), len(lines))
    return '\n'.join(lines[start:end])


def excluded_topics(caption):
    body = post_body(caption)
    names = [name for name, pattern in EXCLUDED_TOPICS.items() if pattern.search(body)]
    if is_english_body(body):
        names.append('english')
    return names


def timestamp(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.tzinfo is None:
        raise ValueError('Observation timestamps must include a timezone')
    return parsed.timestamp()


def count(value):
    """Keep the visible label; abbreviated counts are usable approximate values."""
    raw = str(value).strip() if value is not None else ''
    text = re.sub(r'^(?:팔로워|조회수|followers|views)\s*', '', raw, flags=re.I)
    text = re.sub(r'\s*(?:명|회|followers|views)$', '', text, flags=re.I).strip()
    match = re.fullmatch(r'([\d,]+(?:\.\d+)?)\s*([천만억kKmMbB]?)', text)
    number = None
    if match:
        unit = match[2].lower()
        factor = {'': 1, '천': 1000, '만': 10000, '억': 100000000,
                  'k': 1000, 'm': 1000000, 'b': 1000000000}[unit]
        try:
            number = int(Decimal(match[1].replace(',', '')) * factor)
        except (InvalidOperation, ValueError):
            pass
    return {'raw': raw, 'value': number,
            'precision': 'missing' if number is None else 'approximate' if match[2] else 'exact'}


def build_report(profiles, details, grid, settings, *, generated_at=None, product_checks=None):
    """Use only observations supplied for this run; never reuse yesterday's metrics.

    product_checks maps shortcode -> collection product state (read-only); a found product
    keeps a recipe-like post as a candidate.
    """
    product_checks = product_checks or {}
    started = timestamp(profiles['started_at'])
    if any(timestamp(item['started_at']) != started for item in (details, grid)):
        raise ValueError('Input files belong to different collection snapshots')
    accounts = []
    for row in profiles['accounts']:
        if row.get('observed_at') is not None and timestamp(row['observed_at']) < started:
            raise ValueError('Profile metrics predate the current collection')
        metric = count(row.get('followers'))
        accounts.append({'username': row['username'], 'followers': metric['value'],
                         'followers_display': metric['raw'], 'followers_metric': metric,
                         'observed_at': row.get('observed_at'),
                         'available': row.get('available', bool(row.get('cards', True))),
                         'full_name': row.get('full_name', '')})
    by_account = {row['username']: row for row in accounts}
    card_images = {card['href']: card.get('thumbnail_url')
                   for account in profiles['accounts']
                   for card in (account.get('cards') if isinstance(account.get('cards'), list) else [])
                   if isinstance(card, dict) and card.get('href')}
    if len(by_account) != len(accounts):
        raise ValueError('Duplicate account observations')
    views = {row['href']: row for row in grid['rows']}
    if len(views) != len(grid['rows']):
        raise ValueError('Duplicate view observations')
    posts, seen = [], set()
    for row in details['rows']:
        match = re.fullmatch(r'/([^/]+)/(reel|p)/([A-Za-z0-9_-]+)/', row['href'])
        if not match or match[1] != row['username'] or row['username'] not in by_account:
            raise ValueError('Post identity differs from observed account')
        code = match[3]
        if code in seen:
            raise ValueError('Duplicate post observations')
        seen.add(code)
        published = timestamp(row['last'])
        if not started - WINDOW <= published <= started:
            continue
        account = by_account[row['username']]
        view = views.get(row['href'], {})
        if view.get('observed_at') is not None and timestamp(view['observed_at']) < started:
            raise ValueError('View metrics predate the current collection')
        metric = count(view.get('raw', view.get('views')))
        followers, total = account['followers'], metric['value']
        ratio = total / followers if total is not None and followers and followers > 0 else None
        caption = row.get('caption') or ''
        categories = row.get('categories') or ['생활·기타']
        excluded = excluded_topics(caption)
        if is_clothing(categories):
            excluded.append('clothing')
        signals = product_signals(caption, product_checks.get(code))
        if signals['verdict'] == 'exclude':
            excluded.append('no_product_recipe')
        review_flags = [NO_PRODUCT_FLAG] if signals['verdict'] == 'flag' else []
        eligible = (match[2] == 'reel' and ratio is not None and not excluded
                    and total >= settings.acquisition_min_views
                    and ratio >= settings.acquisition_min_views_per_follower)
        tier = (3 if ratio >= settings.tier3_multiplier else
                2 if ratio >= settings.tier2_multiplier else 1) if eligible else 0
        posts.append({
            'shortcode': code, 'username': row['username'], 'taken_at': published,
            'kind': 'reel' if match[2] == 'reel' else 'image',
            'url': f'https://www.instagram.com/{match[2]}/{code}/',
            'caption': caption, 'hashtags': re.findall(r'#([\w가-힣]+)', caption),
            'views': total, 'views_display': metric['raw'], 'views_metric': metric,
            'followers': followers, 'followers_display': account['followers_display'],
            'views_per_follower': ratio, 'rank_score': ratio or 0,
            'multiplier': ratio or 0, 'tier': tier, 'ranking_mode': MODE,
            'eligible': eligible, 'evaluated_at': started,
            'likes': None, 'comments': None, 'thumb': row.get('thumb'),
            'thumbnail_url': row.get('thumbnail_url') or card_images.get(row['href']),
            'video_duration': row.get('video_duration'), 'flags': list(review_flags), 'terms': [],
            'categories': categories, 'product_signals': signals,
            'age_hours': (started - published) / 3600,
            'baseline': {}, 'ratios': {'views': ratio},
            'metric_status': {'views': metric['precision']},
            'assessment': {'status': 'qualified' if eligible else 'excluded' if excluded
                           else 'unavailable' if ratio is None else 'normal',
                           'label': '기준 통과' if eligible else next(
                               (EXCLUSION_LABELS[name] for name in EXCLUSION_LABELS if name in excluded),
                               '수치 미확인' if ratio is None else '기준 미달'),
                           'reasons': [f'excluded_topic:{name}' for name in excluded],
                           'flags': review_flags,
                           'scope': 'views_per_follower'},
        })
    posts.sort(key=lambda p: (-p['rank_score'], -(p['views'] or 0), -p['taken_at'], p['shortcode']))
    rank = 0
    for post in posts:
        if post['eligible']:
            rank += 1
            post['rank'] = rank
    generated = generated_at if generated_at is not None else time.time()
    return {
        'version': 'daily-72h-v1', 'ranking_mode': MODE, 'is_sample': False,
        'source': 'browser_ui_existing_chrome', 'generated_at': generated,
        'generated_at_kst': datetime.fromtimestamp(generated, KST).strftime('%Y-%m-%d %H:%M'),
        'collection_started_at': started,
        'window': {'start': started - WINDOW, 'end': started, 'hours': 72},
        'criteria': {'version': 1, 'values': {
            't1': settings.acquisition_min_views_per_follower,
            't2': settings.tier2_multiplier, 't3': settings.tier3_multiplier,
            'minViews': settings.acquisition_min_views}},
        'settings': {'recent_days': 3}, 'accounts': accounts, 'posts': posts, 'topics': [],
        'summary': {'accounts': len(accounts), 'posts': len(posts), 'hot': rank,
                    'reels': sum(p['kind'] == 'reel' for p in posts)},
        'collection_verification': {
            'scope': 'current_snapshot', 'approximate_counts_allowed': True,
            'growth_tracking': False,
            'excluded_topics': sorted([*EXCLUDED_TOPICS, *LANGUAGE_EXCLUSIONS, *PRODUCT_EXCLUSIONS]),
            'excluded_categories': ['의류'],
            'excluded_posts': sum(p['assessment']['status'] == 'excluded' for p in posts),
            'flagged_no_product': sum(NO_PRODUCT_FLAG in p['assessment']['flags'] for p in posts),
            'missing_metrics': sum(p['assessment']['status'] == 'unavailable' for p in posts)},
    }


def select_next(registry):
    """Read-only selection. Only completed work is automatically skipped."""
    from .reference_registry import ranked, UNFINISHED
    unfinished = [p for p in registry['posts'].values()
                  if p['production']['state'] in UNFINISHED
                  and not is_clothing(p['reference'].get('categories'))]
    if unfinished:
        return {'action': 'review_existing', 'video_ids': [p['video_id'] for p in unfinished]}
    for item in ranked(registry):
        state = item['production']['state']
        if state in ('completed', 'discarded', 'not_selected'):
            # User decision 2026-10-27: a reviewed completion is final and is not rechecked.
            # User decision 2026-11-16: a discarded video is never reselected.
            # User decision 2026-11-24: variants the user did not select are not recommended.
            continue
        return {'action': 'start' if state == 'not_started' else 'audit_history',
                'video_id': item['video_id'], 'rank': item['reference'].get('rank')}
    return {'action': 'no_candidate'}


def public_production(code, production):
    result = {'state': production.get('state', 'unknown')}
    if result['state'] == 'completed':
        result['completed_video_ready'] = True
    return result


PUBLISHED_RUN_NOTE = '72-hour current snapshot; views/followers; no growth tracking. '


def archived_posts(settings, report, hours):
    """Read the last published observation for each post outside the current window."""
    from .storage import Storage

    end = report.get('collection_started_at')
    if not end or not settings.db_path.is_file():
        return []
    start = end - hours * 3600
    current_start = end - WINDOW
    store = Storage(settings.db_path)
    try:
        runs = store.conn.execute(
            'SELECT started_at, notes FROM runs WHERE started_at >= ? AND started_at < ? '
            'AND notes LIKE ? ORDER BY started_at DESC, id DESC',
            (start, end, PUBLISHED_RUN_NOTE + '%'),
        ).fetchall()
    finally:
        store.close()

    root = settings.data_dir.resolve()
    seen = {post['shortcode'] for post in report['posts']}
    history = []
    for run in runs:
        path = Path(run['notes'][len(PUBLISHED_RUN_NOTE):]).resolve()
        if not path.is_relative_to(root):
            continue
        try:
            snapshot = json.loads(path.read_text('utf8'))
        except (OSError, ValueError):
            continue
        if not isinstance(snapshot, dict) or snapshot.get('ranking_mode') != MODE or snapshot.get('is_sample'):
            continue
        observed = snapshot.get('collection_started_at')
        posts = snapshot.get('posts')
        if (not isinstance(observed, (int, float)) or not run['started_at'] <= observed < run['started_at'] + 1
                or not isinstance(posts, list)):
            continue
        for post in posts:
            code = post['shortcode']
            if code in seen or not start <= post['taken_at'] < current_start:
                continue
            seen.add(code)
            if post['eligible']:
                history.append({**post, 'evaluated_at': observed, 'historical': True})
    return history


def publish(report, settings, snapshot_path):
    """Save current metrics/report and merge production states without starting work."""
    from .models import Post, Profile
    from .storage import Storage
    from .report import write_report
    from .reference_registry import transaction, sync
    prior = snapshot_path.with_name('previous-report.json')
    if settings.report_path.is_file():
        with prior.open('xb') as stream:
            stream.write(settings.report_path.read_bytes())
    store = Storage(settings.db_path)
    try:
        # Reserve novelty before the post upsert: a crash cannot turn an
        # unqueued new post into an old post on the next collection.
        from .collection_products import CollectionProducts
        known = [row[0] for row in store.conn.execute('SELECT shortcode FROM posts')]
        queued = CollectionProducts(settings.data_dir).enqueue(report, known)
        report['collection_products'] = {'queued': queued, 'browser_actions_started': False}
        old = store.profiles()
        from dataclasses import replace
        for account in report['accounts']:
            if account['followers'] is not None:
                profile = old.get(account['username']) or Profile(username=account['username'])
                store.upsert_profile(replace(profile, followers=account['followers']))
        fields = Post.__dataclass_fields__
        posts = []
        for post in report['posts']:
            values = {key: value for key, value in post.items() if key in fields}
            old_post = store.conn.execute('SELECT * FROM posts WHERE shortcode=?', (post['shortcode'],)).fetchone()
            if old_post:
                # These fields are no longer ranking inputs; preserve prior metadata.
                for key in ('likes', 'comments', 'thumbnail_url', 'video_duration', 'media_id'):
                    if values.get(key) is None or values.get(key) == '':
                        values[key] = old_post[key]
            posts.append(Post(**values))
        store.upsert_posts(posts)
        # The browser snapshot supplies observed image URLs; reuse the existing
        # local cache instead of letting expiring CDN URLs become card sources.
        from .thumbs import ensure_thumbnail
        for row, post in zip(report['posts'], posts):
            cached = ensure_thumbnail(settings, post)
            if cached:
                row['thumb'] = cached
        store.record_run(int(report['collection_started_at']), report['source'],
                         sum(a['available'] for a in report['accounts']),
                         sum(not a['available'] for a in report['accounts']),
                         len(report['posts']),
                         PUBLISHED_RUN_NOTE + str(snapshot_path))
        report['collection_verification']['run_id'] = store.last_run()['id']
    finally:
        store.close()
    registry_path = settings.data_dir / 'reference-status.json'
    with transaction(registry_path) as registry:
        sync(registry, report, settings.report_path, report['collection_verification']['run_id'])
        for post in report['posts']:
            production = registry['posts'].get(post['shortcode'], {}).get('production', {})
            post['production'] = public_production(post['shortcode'], production)
        write_report(settings, report)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--observations', type=Path, required=True,
                        help='Folder with current-run profile-cards, post-details and reel-grid-views JSON')
    parser.add_argument('--output', type=Path, required=True, help='New snapshot report path')
    parser.add_argument('--publish', action='store_true',
                        help='Also update local DB/dashboard/registry, preserving production state')
    args = parser.parse_args(argv)
    from .config import load_settings
    inputs = [json.loads((args.observations / name).read_text('utf-8')) for name in
              ('profile-cards.json', 'post-details.json', 'reel-grid-views.json')]
    settings = load_settings()
    from .collection_products import product_check_states
    report = build_report(*inputs, settings, product_checks=product_check_states(settings.data_dir))
    # A new immutable snapshot first; publishing/syncing is a separate explicit step.
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
    if args.publish:
        publish(report, settings, args.output)
    print(f"{report['summary']['hot']} qualified reels from the current 72-hour snapshot")


if __name__ == '__main__':
    main()

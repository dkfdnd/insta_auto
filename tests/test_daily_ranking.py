import copy
import json
from datetime import datetime, timezone

import pytest

from hotpost.config import Settings
from hotpost.daily_ranking import MODE, WINDOW, build_report, count, publish, select_next
from hotpost.reference_registry import load, save, sync, ranked
from hotpost.final_qa import digest


NOW = datetime(2026, 10, 26, 7, tzinfo=timezone.utc).timestamp()


def inputs(rows):
    profiles = {'started_at': NOW, 'accounts': [
        {'username': 'example', 'followers': '팔로워 1만'}]}
    details = {'started_at': NOW, 'rows': []}
    grid = {'started_at': NOW, 'rows': []}
    for code, hours, views in rows:
        href = f'/example/reel/{code}/'
        details['rows'].append({'username': 'example', 'href': href,
                                'last': NOW-hours*3600, 'caption': '제품'})
        grid['rows'].append({'href': href, 'raw': views})
    return profiles, details, grid


@pytest.mark.parametrize('raw,value,precision', [
    ('1.7만', 17000, 'approximate'), ('8만', 80000, 'approximate'),
    ('팔로워 2.3만', 23000, 'approximate'), ('조회수 8,548회', 8548, 'exact'),
    ('1.5K', 1500, 'approximate'), ('8,548', 8548, 'exact'),
    ('숨김', None, 'missing'), (None, None, 'missing'), ('0', 0, 'exact'),
])
def test_visible_counts_keep_labels_and_allow_abbreviations(raw, value, precision):
    metric = count(raw)
    assert metric['value'] == value and metric['precision'] == precision
    assert metric['raw'] == (str(raw) if raw is not None else '')


def test_browser_card_images_survive_report_and_publish_to_local_cache(tmp_path, monkeypatch):
    from PIL import Image
    import io
    from hotpost import thumbs
    profiles, details, grid = inputs([('photo', 1, '8만')])
    href = details['rows'][0]['href']
    profiles['accounts'][0]['cards'] = [{'href': href, 'thumbnail_url': 'https://cdn.example/photo.jpg'}]
    settings = Settings(data_dir=tmp_path/'data', web_dir=tmp_path/'web')
    settings.data_dir.mkdir()
    report = build_report(profiles, details, grid, settings, generated_at=NOW)
    assert report['posts'][0]['thumbnail_url'] == 'https://cdn.example/photo.jpg'
    image = io.BytesIO()
    Image.new('RGB', (30, 50), 'orange').save(image, 'JPEG')
    class Response:
        content = image.getvalue()
        def raise_for_status(self):
            pass
    calls = []
    def get(self, url, **kwargs):
        calls.append(url)
        return Response()
    monkeypatch.setattr(thumbs.requests.Session, 'get', get)
    monkeypatch.setattr(thumbs, 'request_pause', lambda: None)
    publish(report, settings, tmp_path/'snapshot.json')
    assert calls == ['https://cdn.example/photo.jpg']
    saved = json.loads(settings.report_path.read_text('utf8'))
    assert saved['posts'][0]['thumb'] == 'thumbs/photo.jpg'
    with Image.open(settings.thumbs_dir/'photo.jpg') as cached:
        assert cached.size == (30, 50)


def test_thumbnail_cache_reused_with_no_remote_url_and_detail_image_takes_precedence(tmp_path):
    from hotpost.thumbs import ensure_thumbnail
    from hotpost.models import Post
    profiles, details, grid = inputs([('photo', 1, '8万')])
    profiles['accounts'][0]['cards'] = [{'href': details['rows'][0]['href'], 'thumbnail_url': 'profile.jpg'}]
    details['rows'][0]['thumbnail_url'] = 'detail.jpg'
    settings = Settings(data_dir=tmp_path/'data', web_dir=tmp_path/'web', download_thumbs=False)
    assert build_report(profiles, details, grid, settings)['posts'][0]['thumbnail_url'] == 'detail.jpg'
    settings.thumbs_dir.mkdir(parents=True)
    (settings.thumbs_dir/'photo.jpg').write_bytes(b'existing photo')
    assert ensure_thumbnail(settings, Post(shortcode='photo', username='example', kind='reel', taken_at=NOW)) == 'thumbs/photo.jpg'


def test_only_qualified_posts_within_72_hours_rank_across_publication_dates(tmp_path):
    report = build_report(*inputs([
        ('older', 71, '18만'), ('newer', 1, '10만'), ('below', 2, '99,999'),
        ('boundary', 72, '15만'), ('expired', 72.01, '99만'), ('future', -1, '99만'),
    ]), Settings(), generated_at=NOW)
    assert {p['shortcode'] for p in report['posts']} == {'older','newer','below','boundary'}
    assert [p['shortcode'] for p in report['posts'] if p['eligible']] == ['older','boundary','newer']
    assert next(p for p in report['posts'] if p['shortcode']=='older')['rank_score'] == 18
    assert report['criteria']['values']['minViews'] == 100_000
    registry = sync(load(tmp_path/'registry'), report, 'report.json')
    assert [p['video_id'] for p in ranked(registry)] == ['older','boundary','newer']
    assert [p['reference']['rank'] for p in ranked(registry)] == [1,2,3]
    assert not any(key in post for post in report['posts'] for key in ('growth','tracking','velocity'))
    assert report['window']['end'] - report['window']['start'] == WINDOW


def panel(body, comments=()):
    """Collected post-panel text: header, body, then commenter/NBSP/age/text blocks."""
    lines = ['example', '오리지널 오디오', '팔로우', 'example', '\xa0', '수정됨', '•', '2일', body]
    for comment in comments:
        lines += ['viewer', '\xa0', '1일', comment, '답글 달기']
    return '\n'.join(lines)


def test_reels_with_daiso_in_post_body_are_kept_but_excluded_from_ranking(tmp_path):
    captions = {
        'body': panel('다이소 북커버 꿀조합\n\n#북커버'),
        'hashtag': panel('북커버 꿀조합\n\n#다이소꿀템'),
        'english': panel('Best DAISO finds'),
        'comment_only': panel('북커버 꿀조합', ['다이소에도 있나요?']),
        'plain': '수집 형식이 다른 캡션',
    }
    report_inputs = inputs([(code, hours, '18만') for hours, code in enumerate(captions, 1)])
    for row, caption in zip(report_inputs[1]['rows'], captions.values()):
        row['caption'] = caption
    report = build_report(*report_inputs, Settings(), generated_at=NOW)
    by_code = {p['shortcode']: p for p in report['posts']}
    for code in ('body', 'hashtag', 'english'):
        post = by_code[code]
        assert not post['eligible'] and post['tier'] == 0 and 'rank' not in post, code
        assert post['assessment']['status'] == 'excluded'
        assert post['assessment']['reasons'][0] == 'excluded_topic:daiso'
    assert by_code['english']['assessment']['reasons'] == ['excluded_topic:daiso', 'excluded_topic:english']
    assert report['collection_verification']['excluded_posts'] == 3
    registry = sync(load(tmp_path/'registry'), report, 'report.json')
    assert [p['video_id'] for p in ranked(registry)] == ['comment_only', 'plain']


def test_english_channel_reels_are_excluded_but_korean_with_english_words_are_kept(tmp_path):
    captions = {
        'english': panel('It really completes the look of the room and not crazy expensive! #homedecor @olly'),
        'korean_mixed': panel('Nike 에어맥스 말고 이 수납함 진짜 좋아요 #storage'),
        'tags_only': panel('#homedecor #findsunder20'),
        'korean': panel('발 시려울 때 대박'),
    }
    report_inputs = inputs([(code, hours, '18만') for hours, code in enumerate(captions, 1)])
    for row, caption in zip(report_inputs[1]['rows'], captions.values()):
        row['caption'] = caption
    report = build_report(*report_inputs, Settings(), generated_at=NOW)
    by_code = {p['shortcode']: p for p in report['posts']}
    english = by_code['english']
    assert not english['eligible'] and 'rank' not in english
    assert english['assessment']['reasons'] == ['excluded_topic:english']
    assert english['assessment']['label'] == '영어 채널 제외'
    assert all(by_code[code]['eligible'] for code in ('korean_mixed', 'tags_only', 'korean'))
    assert 'english' in report['collection_verification']['excluded_topics']


def test_shoes_count_as_clothing():
    from hotpost.categories import is_clothing
    assert is_clothing(['신발']) and is_clothing(['패션 > 신발']) and is_clothing('shoes')
    assert not is_clothing(['뷰티·패션']) and not is_clothing(['신발장 정리'])


def test_each_day_current_values_requalify_without_prior_metrics_or_baseline(tmp_path):
    first = build_report(*inputs([('growing', 12, '1.7만')]), Settings())
    assert not first['posts'][0]['eligible']
    second = build_report(*inputs([('growing', 36, '10만')]), Settings())
    assert second['posts'][0]['eligible']
    registry = sync(load(tmp_path/'registry'), second, 'second.json')
    registry['posts']['growing']['production']['state'] = 'completed'
    third = build_report(*inputs([('growing', 60, '18만')]), Settings())
    sync(registry, third, 'third.json')
    assert registry['posts']['growing']['production']['state']=='completed'
    assert ranked(registry)[0]['reference']['rank_score']==18


def test_clothing_category_excluded_without_excluding_clothing_care_or_beauty(tmp_path):
    p, d, v = inputs([('clothes', 1, '90만'), ('brush', 2, '18만'),
                      ('storage', 3, '17만'), ('beauty', 4, '16만')])
    categories = [['패션 > 아동의류'], ['청소·세탁'], ['정리·수납'], ['뷰티·패션']]
    captions = ['카키 코트와 블루 타이즈 착장', '코트 보풀제거솔',
                '양말과 옷을 담는 수납함', '새 화장품']
    for row, category, caption in zip(d['rows'], categories, captions):
        row.update(categories=category, caption=caption)
    report = build_report(p, d, v, Settings())
    clothing = next(post for post in report['posts'] if post['shortcode'] == 'clothes')
    assert clothing['assessment']['reasons'] == ['excluded_topic:clothing']
    assert not clothing['eligible'] and clothing['tier'] == 0 and 'rank' not in clothing
    assert [post['rank'] for post in report['posts'] if post['eligible']] == [1, 2, 3]
    assert [post['video_id'] for post in ranked(sync(load(tmp_path/'registry'), report, 'report'))] == ['brush', 'storage', 'beauty']


def test_category_change_preserves_variants_and_removes_old_eligible_clothing(tmp_path):
    from hotpost.reference_registry import mark
    report = build_report(*inputs([('clothes', 1, '90만'), ('next', 2, '18만')]), Settings())
    registry = sync(load(tmp_path/'registry'), report, 'old-report')
    clothing = registry['posts']['clothes']
    clothing['production']['state'] = 'in_progress'
    clothing['variants'] = {'A': {'state': 'completed', 'final_sha256': 'a'*64},
                            'B': {'state': 'not_started'}, 'C': {'state': 'not_started'}}
    before = copy.deepcopy(clothing)
    report['posts'][0]['categories'] = ['의류']  # old report still has tier/rank/eligible
    sync(registry, report, 'new-report')
    assert clothing['variants'] == before['variants']
    assert clothing['production'] == before['production']
    assert not clothing['reference']['in_latest_report']
    assert [post['video_id'] for post in ranked(registry)] == ['next']
    assert select_next(registry) == {'action': 'audit_history', 'video_id': 'next', 'rank': 1}
    with pytest.raises(ValueError, match='Clothing category'):
        mark(registry, 'clothes.B', 'in_progress', 'new attempt', expected='not_started')


def completed(tmp_path, item):
    video, cover = tmp_path/'video.mp4', tmp_path/'cover.png'
    video.write_bytes(b'reviewed video'); cover.write_bytes(b'reviewed cover')
    qa = {'schema_version':1,'video_id':item['video_id'],'task_id':'task','run_id':'run',
          'edit_id':'edit','producer':'producer','reviewed_at':'2026-10-26T07:00:00+09:00',
          'artifacts':{**{name:{'id':name,'sha256':'a'*64} for name in ('script','voice','plan')},
                       'video':{'path':str(video),'sha256':digest(video)},
                       'cover':{'path':str(cover),'sha256':digest(cover)}},
          'checks':{name:{'status':'충족','evidence':[{'asset':asset,'location':'00:01',
                                                   'observation':'Current reviewed content'}]}
                    for name,asset in [('script','script'),('visual','video'),
                                       ('audio_captions','video'),('cover_delivery','cover')]}}
    path=tmp_path/'qa.json'; path.write_text(json.dumps(qa),'utf-8')
    item['production'].update(state='completed',qa_evidence=str(path),final_sha256=digest(video),
                              task_id='task',run_id='run',owner='producer',monitor='monitor')
    return video


def test_completed_rank_stays_visible_and_next_skips_completions_without_recheck(tmp_path):
    report = build_report(*inputs([('first', 10, '18만'), ('second', 1, '13만')]), Settings())
    registry = sync(load(tmp_path/'registry'), report, 'report.json')
    video = completed(tmp_path, registry['posts']['first'])
    assert select_next(registry)=={'action':'audit_history','video_id':'second','rank':2}
    registry['posts']['second']['production']['state']='not_started'
    assert select_next(registry)=={'action':'start','video_id':'second','rank':2}
    assert [p['video_id'] for p in ranked(registry)]==['first','second']
    video.write_bytes(b'changed after review')
    # Reviewed completions are final and are not rechecked later.
    assert select_next(registry)=={'action':'start','video_id':'second','rank':2}


@pytest.mark.parametrize('state', ['in_progress','paused','blocked'])
def test_unfinished_work_outside_current_window_stops_new_selection(tmp_path, state):
    report = build_report(*inputs([('new', 1, '18만')]), Settings())
    registry = sync(load(tmp_path/'registry'), report, 'report.json')
    registry['posts']['old']={'video_id':'old','reference':{'in_latest_report':False},
                              'production':{'state':state}}
    assert select_next(registry)=={'action':'review_existing','video_ids':['old']}


def test_missing_counts_do_not_reuse_stale_values_or_enter_ranking(tmp_path):
    p,d,v=inputs([('post',1,'숨김')])
    assert not build_report(p,d,v,Settings())['posts'][0]['eligible']
    p['accounts'][0]['followers']='확인 불가'
    v['rows'][0]['raw']='8만'
    assert not build_report(p,d,v,Settings())['posts'][0]['eligible']
    d['started_at']=NOW-86400
    with pytest.raises(ValueError,match='different collection'):
        build_report(p,d,v,Settings())


def test_publish_isolated_snapshot_preserves_status_and_does_not_create_growth_tracking(tmp_path):
    settings=Settings(data_dir=tmp_path/'data',web_dir=tmp_path/'web')
    settings.data_dir.mkdir(); settings.web_dir.mkdir()
    report=build_report(*inputs([('post',1,'18만')]),settings,generated_at=NOW)
    registry=sync(load(settings.data_dir/'reference-status.json'),report,'old-report')
    registry['posts']['post']['production']['state']='not_started'
    save(settings.data_dir/'reference-status.json',registry)
    settings.report_path.write_text('{"previous":true}','utf-8')
    snapshot=tmp_path/'snapshot.json'
    publish(report,settings,snapshot)
    saved=json.loads(settings.report_path.read_text('utf-8'))
    assert saved['posts'][0]['production']['state']=='not_started'
    assert json.loads((tmp_path/'previous-report.json').read_text('utf-8'))=={'previous':True}
    from hotpost.storage import Storage
    store=Storage(settings.db_path)
    assert store.conn.execute('select count(*) from hot_view_tracking').fetchone()[0]==0
    assert store.conn.execute('select count(*) from metric_observations').fetchone()[0]==0
    assert store.last_run()['posts']==1
    store.close()


def test_registered_completion_opens_current_media_and_rejects_changed_bytes(tmp_path):
    from hotpost.post_preparation import PostPreparation
    settings=Settings(data_dir=tmp_path/'data')
    settings.data_dir.mkdir()
    report=build_report(*inputs([('post',1,'18만')]),settings)
    registry=sync(load(settings.data_dir/'reference-status.json'),report,'report.json')
    video=completed(settings.data_dir,registry['posts']['post'])
    save(settings.data_dir/'reference-status.json',registry)
    service=PostPreparation(settings)
    result=service.get('post')
    assert result['media']['final'].endswith('?v='+digest(video))
    assert service.media('post','final',digest(video))==video
    original=digest(video)
    video.write_bytes(b'changed')
    assert service.get('post')['media']['final'] is None
    with pytest.raises(FileNotFoundError):
        service.media('post','final',original)


RECIPE = ('(광고)🎄 연말 홈파티에 이거 꼭 만드세요!\n이거 한번 만들어 보세요! 😍\n'
          '여기에 상큼한 특제소스까지 더해지니까\n✨ 특히 특제소스에 들어가는\n비법 재료 한 가지가 진짜 포인트예요.\n'
          "💌 댓글에 ’메리‘ 남겨주시면\n자세한 레시피와 특제소스 비법까지\n알려드릴게요!\n"
          '📌 연말 홈파티를 위해 미리 저장해 두세요!\n#크리스마스요리 #연말홈파티 #연어김밥')


def test_group_buy_posts_are_excluded_but_tool_posts_stay():
    captions = {
        'open': panel('🔥 11월 23일 오전 10시\n유리제로 X9 한정수량 OPEN!\n댓글로 알림 남겨주세요'),
        'word': panel('이번 플리노 워치폰 공동구매로 소개해 드릴게요'),
        'notice': panel('#공구예고 품절대란템\n내일 8차 공구 오픈합니다'),
        'running': panel('로코 공구 최저가로 만나보실 수 있어요\n한일 욕실온풍기 공구중'),
        'spaced_running': panel('🛒 현재 공구 중\n디어커스 × 오늘의집 기획전 11/30까지!'),
        'tools': panel('베란다에서 각종 공구 • 쇼핑백 정리\n무타공이라 공구상자 꺼낼 필요도 없어요 #전동공구 #DIY공구'),
        'open_shelf': panel('11월 25일 새로 들인 오픈형 선반이에요\n오픈런해서 데려왔어요 제품 정보 보내드릴게요'),
    }
    report_inputs = inputs([(code, hours, '18만') for hours, code in enumerate(captions, 1)])
    for row, caption in zip(report_inputs[1]['rows'], captions.values()):
        row['caption'] = caption
    report = build_report(*report_inputs, Settings(), generated_at=NOW)
    by_code = {p['shortcode']: p for p in report['posts']}
    for code in ('open', 'word', 'notice', 'running', 'spaced_running'):
        post = by_code[code]
        assert not post['eligible'] and 'rank' not in post, code
        assert post['assessment']['reasons'] == ['excluded_topic:group_buy'], code
        assert post['assessment']['label'] == '공동구매 제외'
    for code in ('tools', 'open_shelf'):
        assert by_code[code]['eligible'], code
    assert 'group_buy' in report['collection_verification']['excluded_topics']


def test_clear_no_product_recipe_is_excluded_but_product_posts_and_found_products_stay(tmp_path):
    captions = {
        'recipe': panel(RECIPE),
        # Recipe that sells the products it uses through the profile link: a real product candidate.
        'recipe_with_product': panel('#광고 초간단 스키야키우동 레시피\n📌사용제품(프로필링크)\n✔️우동면\n'
                                     '1. 고기를 볶아주세요\n#우동'),
        # Knitting kit: "만들어 보세요"/"재료" but sold with a profile link number.
        'kit': panel('🔗 프로필 링크 [191번]에서 바로 확인 가능해요!\n키트로 필요한 재료도 함께 들어 있어요\n'
                     '정성 담긴 손뜨개 선물 한번 만들어 보세요.'),
        'product': panel("댓글에 '나도' 남겨주세요\n✔️ 높이 조절 가능한 선반\n제품 정보 보내드릴게요"),
        'weak_hint': panel('오늘 저녁은 이거 하나면 끝\n재료 손질도 쉽고 양념도 간단해요'),
        'checked_recipe': panel(RECIPE),
        'vlog': panel('맞벌이부부 코스트코에서 장보고 냉장고 채우기\n밀키트와 간편식 위주로'),
    }
    report_inputs = inputs([(code, hours, '18만') for hours, code in enumerate(captions, 1)])
    for row, caption in zip(report_inputs[1]['rows'], captions.values()):
        row['caption'] = caption
    report = build_report(*report_inputs, Settings(), generated_at=NOW,
                          product_checks={'checked_recipe': 'public_landing_verified', 'product': 'pending'})
    by_code = {p['shortcode']: p for p in report['posts']}
    recipe = by_code['recipe']
    assert not recipe['eligible'] and recipe['tier'] == 0 and 'rank' not in recipe
    assert recipe['assessment']['status'] == 'excluded'
    assert recipe['assessment']['reasons'] == ['excluded_topic:no_product_recipe']
    assert recipe['assessment']['label'] == '상품 없는 레시피 제외'
    assert recipe['product_signals']['product'] == []
    for code in ('recipe_with_product', 'kit', 'product', 'checked_recipe', 'vlog'):
        post = by_code[code]
        assert post['eligible'] and post['assessment']['flags'] == [] and post['flags'] == [], code
    weak = by_code['weak_hint']
    assert weak['eligible'] and weak['assessment']['flags'] == ['product_check:no_product_suspect']
    assert weak['flags'] == ['product_check:no_product_suspect']
    verification = report['collection_verification']
    assert 'no_product_recipe' in verification['excluded_topics']
    assert verification['excluded_posts'] == 1 and verification['flagged_no_product'] == 1
    registry = sync(load(tmp_path/'registry'), report, 'report.json')
    ranked_codes = [p['video_id'] for p in ranked(registry)]
    assert 'recipe' not in ranked_codes and 'checked_recipe' in ranked_codes and 'weak_hint' in ranked_codes
    assert registry['posts']['weak_hint']['reference']['assessment']['flags'] == ['product_check:no_product_suspect']


def test_next_skips_references_whose_variants_were_all_not_selected(tmp_path):
    report = build_report(*inputs([('first', 10, '18만'), ('second', 1, '13만')]), Settings())
    registry = sync(load(tmp_path/'registry'), report, 'report.json')
    registry['posts']['first']['production']['state'] = 'not_selected'
    registry['posts']['second']['production']['state'] = 'not_started'
    assert select_next(registry) == {'action': 'start', 'video_id': 'second', 'rank': 2}
    registry['posts']['second']['production']['state'] = 'not_selected'
    assert select_next(registry) == {'action': 'no_candidate'}
    # Not-selected references stay visible in the ranking; only selection skips them.
    assert [p['video_id'] for p in ranked(registry)] == ['first', 'second']

import json
import sqlite3
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from hotpost.collection_products import CollectionProducts, read_result, keyword_from_caption
from hotpost.post_preparation import PostPreparation


STORE = 'https://influencers.coupang.com/s/own'
PRODUCT = 'https://www.coupang.com/vp/products/123?itemId=456&vendorItemId=789'
LINK = 'https://link.coupang.com/re/AFFSDP?lptag=own&portal=CREATOR&pageKey=123&itemId=456&vendorItemId=789'


def report(*codes):
    return dict(is_sample=False, ranking_mode='views_per_follower_72h', collection_started_at=100,
                posts=[dict(shortcode=c,username='author',caption='댓글에 ‘텐트’ 남겨주세요',eligible=True,kind='reel') for c in codes])


@pytest.fixture
def service(tmp_path):
    root=tmp_path/'data';root.mkdir()
    ledger=CollectionProducts(root)
    ledger.configure('collector',STORE,'살림템','existing-extension')
    (root/'report.json').write_text(json.dumps(report('new','other')),'utf8')
    return ledger


def evidence(service, name, **fields):
    path=service.root/(name+'.json')
    path.write_text(json.dumps(dict(observed_at=time.time(),**fields)),'utf8')
    return path


def begin(service, code='new'):
    service.enqueue(report(code))
    proof=evidence(service,'preflight',account='collector',author='author',shortcode=code,
                   browser_extension='existing-extension',storefront_url=STORE,
                   keyword='텐트',caption='댓글에 ‘텐트’ 남겨주세요',dm_baseline=['old-message'])
    return service.begin(code,proof)


def test_only_truly_new_qualified_posts_queue_and_no_backfill_on_configure(tmp_path):
    root=tmp_path/'data';root.mkdir()
    (root/'report.json').write_text(json.dumps(report('old')),'utf8')
    ledger=CollectionProducts(root)
    ledger.configure('collector',STORE,'살림템','existing-extension')
    r=report('old','new','low','image','daiso')
    r['posts'][2]['eligible']=False;r['posts'][3]['kind']='image'
    r['posts'][4]['caption']='다이소 제품'
    assert ledger.enqueue(r)==['new']
    assert ledger.enqueue(r)==[]
    r['posts'][2]['eligible']=True
    assert ledger.enqueue(r)==[]  # previously observed ineligible is not newly collected
    assert [s['shortcode'] for s in ledger.items()]==['new']


def test_durable_outbox_survives_later_upsert_and_repeated_publish(service):
    assert service.enqueue(report('new'))==['new']
    assert service.enqueue(report('new'),known=['new'])==[]
    assert service.get('new')['status']=='pending'
    current=report('new');current['collection_started_at']=101
    (service.root/'report.json').write_text(json.dumps(current),'utf8')
    assert begin(service)['status']=='comment_reserved'


def test_legacy_attempt_blocks_new_comment_and_our_reservation_blocks_legacy(service):
    with service.store.connect() as db:
        db.execute('INSERT INTO effects VALUES(?,?,?,?,?,?,?,?)',('collector','new','product_discovery','old','error','{}',1,1))
    with pytest.raises(ValueError,match='기존 상품 확인'):
        begin(service)
    assert service.get('new')['status']=='pending'


def test_duplicate_begin_and_parallel_second_post_refused(service):
    state=begin(service)
    with pytest.raises(ValueError,match='이미 시작'):
        begin(service)
    with pytest.raises(ValueError,match='앞선 상품'):
        begin(service,'other')
    with service.store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM effects WHERE kind='product_discovery'").fetchone()[0]==1
    service.fail('new',state['token'],'DM timeout, no retry')
    with pytest.raises(ValueError,match='이미 시작'):
        begin(service)


def advance_to_link(service):
    state=begin(service);token=state['token']
    service.advance('new',token,'comment_confirmed',evidence(service,'comment',account='collector',comment_id='new-comment',keyword='텐트'))
    with pytest.raises(ValueError,match='새 DM'):
        service.advance('new',token,'dm_received',evidence(service,'old-dm',sender='author',incoming=True,message_id='old-message'))
    service.advance('new',token,'dm_received',evidence(service,'dm',sender='author',incoming=True,message_id='new-message'))
    service.reserve_action('new',token,'product_button')
    with pytest.raises(ValueError,match='이미 예약'):
        service.reserve_action('new',token,'product_button')
    service.advance('new',token,'product_verified',evidence(service,'product',product_url=PRODUCT,product_name='exact tent',dm_button_url='https://example.test/button',message_id='new-message'))
    service.advance('new',token,'link_reserved',evidence(service,'store',storefront_url=STORE,collection='살림템'))
    return token


def completion(service, **changes):
    value=dict(one_link=LINK,product_name='exact tent',product_url=PRODUCT,storefront_url=STORE,
               landing_verified=True,final_url=PRODUCT,store_record_evidence=dict(one_link=LINK,storefront_url=STORE,
               product_id='123',item_id='456',vendor_item_id='789'))
    value.update(changes)
    return evidence(service,'completion',**value)


def test_exact_landing_and_own_store_required_then_read_reuses_without_draft_write(service):
    token=advance_to_link(service)
    with pytest.raises(ValueError,match='상품 또는 옵션'):
        service.advance('new',token,'completed',completion(service,final_url=PRODUCT.replace('456','999')))
    with pytest.raises(ValueError,match='내 스토어'):
        service.advance('new',token,'completed',completion(service,storefront_url=STORE+'wrong'))
    service.advance('new',token,'completed',completion(service))
    assert read_result(service.root,'new')['one_link']==LINK
    prep=PostPreparation(SimpleNamespace(data_dir=service.root))
    assert prep.get('new')['draft']['product_link']==LINK
    with prep.connect() as db:
        assert db.execute('SELECT COUNT(*) FROM drafts').fetchone()[0]==0
    current=prep.get('new');current['draft']['product_link']='https://example.test/user-choice'
    prep.save('new',dict(revision=0,draft=current['draft']))
    assert prep.get('new')['draft']['product_link']=='https://example.test/user-choice'


def test_prior_evidence_mutation_blocks_completion(service):
    token=advance_to_link(service)
    (service.root/'comment.json').write_text('{}','utf8')
    with pytest.raises(ValueError,match='근거 파일'):
        service.advance('new',token,'completed',completion(service))
    assert service.get('new')['status']=='link_reserved'


def test_keyword_comes_from_post_body_not_global_nado():
    assert keyword_from_caption("📌댓글에 ‘오프너’ 남겨주세요")['keyword']=='오프너'
    assert keyword_from_caption("궁금하신분들 '원목' 남겨주세요")['keyword']=='원목'
    assert keyword_from_caption('아무 댓글이나 남겨주세요')['keyword']=='나도'
    with pytest.raises(ValueError):
        keyword_from_caption('제품 소개입니다')


def test_unpublished_snapshot_cannot_start_comment(service):
    r=report('future');r['collection_started_at']=999
    service.enqueue(r)
    proof=evidence(service,'future',account='collector',author='author',shortcode='future',
                   browser_extension='existing-extension',storefront_url=STORE,
                   keyword='텐트',caption='댓글에 ‘텐트’ 남겨주세요',dm_baseline=[])
    with pytest.raises(ValueError,match='현재 리포트'):
        service.begin('future',proof)


def test_prior_ui_link_attempt_blocks_collection_and_completed_collection_blocks_ui(service):
    prep=PostPreparation(SimpleNamespace(data_dir=service.root))
    with prep.connect() as db:
        db.execute('INSERT INTO coupang_link_jobs VALUES(?,?,?,?,?,?,?,?,?)',('prior','new','failed','{}','{}','failed',1,1,1))
    with pytest.raises(ValueError,match='원링크 시도'):
        begin(service)


def test_read_absent_result_creates_no_ledger(tmp_path):
    assert read_result(tmp_path,'new') is None
    assert not (tmp_path/'monetization').exists()


def test_legacy_recovery_does_not_reclassify_live_collection_and_unknown_not_overwritten(service):
    token=advance_to_link(service)
    service.store.recover_abandoned()
    with service.store.connect() as db:
        assert db.execute("SELECT status FROM effects WHERE kind='product_discovery'").fetchone()[0]=='dispatching'
        db.execute("UPDATE effects SET status='unknown' WHERE kind='product_discovery'")
    with pytest.raises(ValueError,match='불명확'):
        service.advance('new',token,'completed',completion(service))
    with service.store.connect() as db:
        assert db.execute("SELECT status FROM effects WHERE kind='product_discovery'").fetchone()[0]=='unknown'


def test_verified_own_prior_success_reused_without_new_comment(service):
    prep=PostPreparation(SimpleNamespace(data_dir=service.root))
    result=dict(status='one_link_ready',one_link=LINK,landing_verified=True,final_url=PRODUCT,
                product_name='exact tent',storefront_url=STORE)
    with prep.connect() as db:
        db.execute('INSERT INTO coupang_link_jobs VALUES(?,?,?,?,?,?,?,?,?)',
                   ('prior','new','completed','{}',json.dumps(result),'done',1,1,1))
    assert begin(service)['reused_link_job_id']=='prior'
    assert read_result(service.root,'new')['one_link']==LINK
    with service.store.connect() as db:
        assert db.execute('SELECT COUNT(*) FROM effects').fetchone()[0]==0


def test_shared_admission_prevents_concurrent_ui_and_collection_start(service):
    from hotpost.collection_products import admission
    from hotpost.post_coupang_link import start
    prep=PostPreparation(SimpleNamespace(data_dir=service.root))
    with admission(service.root):
        with pytest.raises(ValueError,match='busy'):
            start(prep,'new',{})
        with pytest.raises(ValueError,match='busy'):
            begin(service)


def test_follow_gate_then_new_product_dm_provenance(service):
    state=begin(service);token=state['token']
    service.advance('new',token,'comment_confirmed',evidence(service,'comment',account='collector',comment_id='new-comment',keyword='텐트'))
    service.advance('new',token,'dm_received',evidence(service,'gate',sender='author',incoming=True,message_id='gate-message'))
    service.reserve_action('new',token,'follow')
    service.reserve_action('new',token,'follow_check')
    service.advance('new',token,'dm_received',evidence(service,'followup',sender='author',incoming=True,message_id='product-message'))
    assert service.get('new')['steps']['dm_received']['value']['message_id']=='gate-message'
    assert service.get('new')['steps']['dm_received_followup']['value']['message_id']=='product-message'
    with pytest.raises(ValueError,match='DM 버튼'):
        service.advance('new',token,'product_verified',evidence(service,'wrong-message',product_url=PRODUCT,product_name='tent',dm_button_url='https://example.test/button',message_id='gate-message'))
    service.advance('new',token,'product_verified',evidence(service,'product',product_url=PRODUCT,product_name='tent',dm_button_url='https://example.test/button',message_id='product-message'))


def public_landing(service, rows):
    path=service.root/'obs'/'product-landing-details.json'
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(rows,ensure_ascii=False),'utf8')
    return path


LANDING=dict(shortcode='new',username='author',at='2026-11-23T22:40:29.312Z',title='정싱 주방 선반 | 쿠팡',
             url='https://www.coupang.com/vp/products/123?itemId=456&vendorItemId=789&lptag=AFother&portal=CREATOR')


def test_public_landing_is_a_separate_state_and_never_advances_the_comment_queue(service):
    from hotpost.collection_products import public_record, product_check_states
    service.enqueue(report('new','other'))
    with service.store.connect() as db:
        effects=db.execute('SELECT COUNT(*) FROM effects').fetchone()[0]
    before=service.get('new')
    proof=public_landing(service,[dict(username='other',label='759. 선반',href='https://example.test/l/1'),LANDING])
    record=service.record_public_landing('new',proof,profile_link='759')
    assert record['status']=='public_landing_verified' and record['evidence_intact']
    assert (record['product_id'],record['item_id'],record['vendor_item_id'])==('123','456','789')
    assert record['product_url']==PRODUCT and record['title']=='정싱 주방 선반 | 쿠팡'
    assert record['profile_link_number']=='759' and record['option_confirmed'] is False
    assert record['comment_dm_evidence'] is False and record['own_creator_link_verified'] is False
    assert record['evidence']['path']==str(proof.resolve())
    # Existing queue state and the effects ledger are untouched.
    assert service.get('new')==before
    with service.store.connect() as db:
        assert db.execute('SELECT COUNT(*) FROM effects').fetchone()[0]==effects
    assert read_result(service.root,'new')['status']=='pending'
    assert public_record(service.root,'new')['title']==record['title']
    assert product_check_states(service.root)=={'new':'public_landing_verified','other':'pending'}
    shown=service.show('new')
    assert shown['upload_start']=='confirm_option_then_issue_own_one_link'
    assert shown['queue']['status']=='pending' and shown['public_landing']['vendor_item_id']=='789'
    assert service.show('other')['upload_start']=='find_product'
    # The comment/DM path still starts normally; the public record is not a comment/DM proof.
    assert begin(service)['status']=='comment_reserved'
    # Idempotent for the same evidence; a different product is never overwritten.
    assert service.record_public_landing('new',proof,profile_link='759')['recorded_at']==record['recorded_at']
    other=public_landing(service,[{**LANDING,'url':PRODUCT.replace('789','790')}])
    with pytest.raises(ValueError,match='덮어쓰지'):
        service.record_public_landing('new',other)
    # Evidence edited afterwards is reported, not silently trusted.
    proof.write_text('[]','utf8')
    assert public_record(service.root,'new')['evidence_intact'] is False
    assert service.show('new')['upload_start']=='find_product'


def test_public_landing_requires_exact_identity_matching_author_and_current_evidence(service):
    service.enqueue(report('new'))
    with pytest.raises(ValueError,match='벤더아이템'):
        service.record_public_landing('new',public_landing(service,[{**LANDING,'url':'https://www.coupang.com/vp/products/123'}]))
    with pytest.raises(ValueError,match='상품 상세'):
        service.record_public_landing('new',public_landing(service,[{**LANDING,'url':'https://www.coupang.com/np/search?q=x'}]))
    with pytest.raises(ValueError,match='원작성자'):
        service.record_public_landing('new',public_landing(service,[{**LANDING,'username':'someone'}]))
    with pytest.raises(ValueError,match='이전'):
        service.record_public_landing('new',public_landing(service,[{**LANDING,'at':50}]))
    with pytest.raises(ValueError,match='하나로'):
        service.record_public_landing('new',public_landing(service,[LANDING,LANDING]))
    with pytest.raises(ValueError,match='대기열'):
        service.record_public_landing('absent',public_landing(service,[{**LANDING,'shortcode':'absent'}]))
    outside=service.root.parent/'outside.json';outside.write_text(json.dumps([LANDING]),'utf8')
    with pytest.raises(ValueError,match='data 폴더'):
        service.record_public_landing('new',outside)
    assert service.public_items()==[]


def test_public_landing_profile_number_from_caption_and_cli_show(service, monkeypatch, capsys):
    from hotpost import collection_products
    r=report('new');r['posts'][0]['caption']='댓글에 ‘텐트’ 남겨주세요\n💌 프로필링크 19번에서도 확인 가능해요'
    service.enqueue(r)
    proof=public_landing(service,[LANDING])
    with pytest.raises(ValueError,match='본문의 프로필'):
        service.record_public_landing('new',proof,profile_link='20')
    assert service.record_public_landing('new',proof)['profile_link_source']=='caption'
    monkeypatch.setattr('hotpost.config.load_settings',lambda:SimpleNamespace(data_dir=service.root))
    collection_products.main(['show','new'])
    shown=json.loads(capsys.readouterr().out)
    assert shown['public_landing']['profile_link_number']=='19'
    assert shown['public_landing']['status']=='public_landing_verified'

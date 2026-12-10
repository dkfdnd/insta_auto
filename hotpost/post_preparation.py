"""Independent publication drafts; historical production files are read-only inputs."""
from __future__ import annotations
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import time
from .post_preparation_content import build_copy, build_dm_copy, DM_MESSAGE
from .post_media_rules import DISCLOSURE_VERSION, without_opening_interjection
from .post_reference import original_post_url, original_video

# Compatibility for historical callers; configured installations use accounts().
ACCOUNTS = ('mr.salrim', '__ariddaum__')

CHOICES = ('recommended', 'hook', 'curiosity', 'benefit')


class DraftConflict(ValueError):
    pass


def shortcode(value):
    # A/B/C editions of one reference are addressed as SHORTCODE.A/B/C (2026-11-10).
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,100}(?:\.[ABC])?', value):
        raise ValueError('올바른 게시물을 선택하세요.')
    return value


class PostPreparation:
    def accounts(self):
        from .installation_settings import read
        return read(self.root)['values']['publication_accounts']

    def __init__(self, settings):
        self.settings = settings
        self.root = settings.data_dir.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / 'post-preparation.sqlite3'
        with self.connect() as db:
            from .post_coupang_link import initialize
            initialize(db)
            db.execute('''CREATE TABLE IF NOT EXISTS drafts (
                shortcode TEXT PRIMARY KEY, revision INTEGER NOT NULL,
                value TEXT NOT NULL, updated REAL NOT NULL)''')
            db.execute('''CREATE TABLE IF NOT EXISTS thumbnail_jobs (
                id TEXT PRIMARY KEY, shortcode TEXT NOT NULL, status TEXT NOT NULL,
                message TEXT NOT NULL, text TEXT NOT NULL, created REAL NOT NULL,
                updated REAL NOT NULL, owner_pid INTEGER NOT NULL, owner_birth REAL NOT NULL)''')

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def _file(self, value):
        if not value:
            return None
        try:
            path = Path(value).resolve(strict=True)
            return path if path.is_file() and path.is_relative_to(self.root) else None
        except (OSError, ValueError, RuntimeError):
            return None

    def source(self, code):
        code = shortcode(code)
        registered = self._registered_source(code)
        if registered is not None:
            return registered
        independent = self._independent_source(code)
        if independent:
            return independent
        historical = self.root / 'studio' / 'studio.sqlite3'
        state = {}
        if historical.is_file():
            with sqlite3.connect(historical.as_uri() + '?mode=ro', uri=True) as db:
                row = db.execute('SELECT state FROM tasks WHERE shortcode=?', (code,)).fetchone()
                if row:
                    state = json.loads(row[0])
        runs = {r['id']: r for r in state.get('runs', [])}
        completed = []
        for edit in state.get('edits', []):
            run = next((r for r in runs.values() if r.get('artifacts', {}).get('edit_id') == edit.get('id')
                        and r.get('status') == 'completed'), None)
            if edit.get('export_verified') and run and self._file(edit.get('export_path') or edit.get('preview_path')):
                completed.append((edit, run))
        chosen = next((pair for pair in completed if pair[1]['id'] == state.get('latest_completed_run_id')), None)
        if chosen is None and completed:
            chosen = max(completed, key=lambda pair: pair[1].get('completed') or pair[1].get('created') or 0)
        edit, run = chosen or ({}, {})
        plan = {}
        plan_path = self._file(edit.get('plan_path'))
        if plan_path and plan_path.stat().st_size <= 8 * 1024 * 1024:
            try:
                plan = json.loads(plan_path.read_text('utf-8'))
            except (OSError, ValueError):
                pass
        script_id = edit.get('script_id') or state.get('script_id')
        script = next((s.get('text', '') for s in state.get('scripts', []) if s.get('id') == script_id), '')
        spoken_text = plan.get('voice', {}).get('spoken_text') or script
        document = plan.get('thumbnail_document') or {}
        lines = plan.get('cover_spec', {}).get('lines')
        cover = '\n'.join(str(x) for x in lines) if isinstance(lines, list) else plan.get('cover_text', '')
        if not cover and isinstance(document.get('lines'), list):
            cover = '\n'.join(str(x) for x in document['lines'])
        media = {'reference': self._file(state.get('reference_video')),
                 'final': self._file(edit.get('export_path') or edit.get('preview_path')),
                 'cover': self._file(edit.get('cover_path'))}
        background = self._file(plan.get('cover_spec', {}).get('background_path'))
        font = (plan.get('cover_font_style') or plan.get('cover_spec', {}).get('font') or {}).get('font_path')
        font = Path(font) if font else None
        base_final = media['final']
        from .post_thumbnail import active_assets
        active = active_assets(self, code, edit.get('id'))
        rules = {}
        if active:
            media.update(final=self._file(active['final']), cover=self._file(active['cover']))
            cover = active['text']
            base_final = self._file(active.get('body_final')) or base_final
            spoken_text = active.get('spoken_text', spoken_text)
            rules = active.get('rules', {})
        # Copy drafts are normalized separately; this alone never certifies old audio.
        script = without_opening_interjection(spoken_text)
        return {'run_id': run.get('id'), 'edit_id': edit.get('id'), 'script': script,
                'cover_text': cover, 'media': media, 'media_version': active['version'] if active else None,
                'base_final': base_final, 'thumbnail_background': background, 'thumbnail_font': font,
                'spoken_text': spoken_text, 'publication_rules': rules,
                'thumbnail_style': plan.get('cover_spec', {}).get('style', {}),
                'thumbnail_ready': bool(base_final and background and font and font.is_file())}

    def _registered_source(self, code):
        """Current independent completions take precedence over historical Studio."""
        registry_path = self.root / 'reference-status.json'
        if not registry_path.is_file():
            return None
        from .reference_registry import load, standard_variant
        base, _, variant = code.partition('.')
        post = load(registry_path)['posts'].get(base, {})
        variants = post.get('variants', {})
        # A가 not_selected인 레퍼런스는 처음 완료된 편을 완성본으로 읽는다.
        production = (variants.get(variant, {}) if variant
                      else variants.get(standard_variant(variants)) or post.get('production', {}))
        if production.get('state') != 'completed':
            return None
        empty = {'run_id': production.get('run_id'), 'edit_id': None, 'script': '', 'cover_text': '',
                 'media': {'reference': original_video(self.root, base), 'final': None, 'cover': None}, 'media_version': None,
                 'base_final': None, 'thumbnail_background': None, 'thumbnail_font': None,
                 'spoken_text': '', 'publication_rules': {}, 'thumbnail_style': {}, 'thumbnail_ready': False}
        path = self._file(production.get('qa_evidence'))
        if path is None:
            return empty
        if path.suffix.lower() == '.md' and re.fullmatch(r'[a-f0-9]{64}', production.get('final_sha256') or ''):
            archived = self._independent_source(code, finalized_sha=production['final_sha256'])
            if archived:
                archived['run_id'] = production.get('run_id')
                archived['media']['reference'] = empty['media']['reference'] or archived['media']['reference']
                return archived
        try:
            qa = json.loads(path.read_text('utf-8'))
            video = self._file(qa['artifacts']['video']['path'])
            cover = self._file(qa['artifacts']['cover']['path'])
            if not video or not cover:
                return empty
            from .final_qa import digest
            # Completed reviews are final; only make sure the served file is the reviewed one.
            if digest(video) != production.get('final_sha256'):
                return empty
            empty.update(edit_id=qa['edit_id'], base_final=video,
                         media_version=production.get('final_sha256'))
            empty['media'].update(final=video, cover=cover)
            from .final_qa import digest
            script = self._file(qa['artifacts']['script'].get('path'))
            if script and digest(script) == qa['artifacts']['script']['sha256']:
                empty['spoken_text'] = script.read_text('utf-8')
                empty['script'] = without_opening_interjection(empty['spoken_text'])
            plan_path = self._file(qa['artifacts']['plan'].get('path'))
            if plan_path and plan_path.stat().st_size <= 8*1024*1024 and digest(plan_path) == qa['artifacts']['plan']['sha256']:
                plan = json.loads(plan_path.read_text('utf-8'))
                lines = plan.get('cover_spec', {}).get('lines')
                empty['cover_text'] = '\n'.join(str(line) for line in lines) if isinstance(lines, list) else plan.get('cover_text', '')
                plan_text = plan.get('script_text')
                revision = plan.get('caption_revision') or {}
                original = empty['spoken_text'].strip()
                if (revision.get('selected_script_sha256') == qa['artifacts']['script']['sha256']
                        and revision.get('before') and isinstance(revision.get('after'), str)):
                    original = original.replace(revision['before'], revision['after'], 1)
                if original and isinstance(plan_text, str) and plan_text.strip() == original:
                    empty['_story_inputs'] = (path, qa, plan)
            receipt_path = self._file(video.parent / 'delivery-receipt.json')
            if receipt_path:
                receipt = json.loads(receipt_path.read_text('utf-8'))
                if (isinstance(receipt, dict) and receipt.get('schema_version') == 1
                        and receipt.get('disclosure') == DISCLOSURE_VERSION
                        and self._file(receipt.get('video')) == video
                        and self._file(receipt.get('cover')) == cover
                        and receipt.get('video_sha256') == production.get('final_sha256')
                        and receipt.get('cover_sha256') == qa['artifacts']['cover']['sha256'] == digest(cover)):
                    empty['publication_rules'] = {'advertising_disclosure': DISCLOSURE_VERSION}
        except (ValueError, OSError, KeyError, TypeError):
            pass
        return empty

    def _independent_source(self, code, *, finalized_sha=None):
        """Read a verified independent delivery without creating a Studio task."""
        path = self.root / 'post-preparations' / code / 'independent.json'
        try:
            if not path.is_file() or path.stat().st_size > 1024 * 1024:
                return None
            value = json.loads(path.read_text('utf-8'))
            if value.get('completion_verified') is not True:
                return None
            if finalized_sha and value['sha256'].get('final') != finalized_sha:
                return None
            final, cover = (self._file(value.get(key)) for key in ('final', 'cover'))
            if not final or not cover:
                return None
            if final.suffix.lower() != '.mp4' or cover.suffix.lower() not in ('.png', '.jpg', '.jpeg', '.webp'):
                return None
            for key, media in (('final', final), ('cover', cover)):
                if hashlib.sha256(media.read_bytes()).hexdigest() != value['sha256'][key]:
                    return None
            version = finalized_sha or value['version']
            if not isinstance(version, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', version):
                return None
            spoken = value['spoken_text']
            return {'run_id': version, 'edit_id': version,
                    'script': without_opening_interjection(spoken), 'spoken_text': spoken,
                    'cover_text': value['cover_text'],
                    'media': {'final': final, 'cover': cover, 'reference': self._file(value.get('reference'))},
                    'media_version': version, 'base_final': final,
                    'thumbnail_background': None, 'thumbnail_font': None, 'thumbnail_style': {},
                    'thumbnail_ready': False, 'publication_rules': value.get('rules', {})}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

    def defaults(self, code, source):
        options = dict.fromkeys(CHOICES, '')
        options['recommended'] = source['cover_text']
        for seeds in (Path(__file__).with_name('post_preparation_copy.json'), self.root / 'post-preparation-copy.json'):
            if not seeds.is_file():
                continue
            try:
                entry = json.loads(seeds.read_text('utf-8')).get(code, {})
                for key in CHOICES[1:]:
                    if isinstance(entry.get(key), str):
                        options[key] = entry[key][:120]
            except (OSError, ValueError, AttributeError):
                pass
        copy = build_copy(code, source['script'], options['benefit'])
        return {'selected_accounts': [], 'thumbnail_options': options, 'selected_thumbnail': 'recommended',
                **copy, **build_dm_copy(code, source['cover_text'] or source['script']),
                'product_link': ''}

    def get(self, code):
        code = shortcode(code)
        source = self.source(code)
        with self.connect() as db:
            row = db.execute('SELECT * FROM drafts WHERE shortcode=?', (code,)).fetchone()
        draft = json.loads(row['value']) if row else self.defaults(code, source)
        # Hydrate old drafts in memory; never rewrite the user's other saved fields.
        draft = {**build_dm_copy(code, source['cover_text'] or source['script']), **draft,
                 'dm_message': DM_MESSAGE}
        from .collection_products import read_result
        collection_product = read_result(self.root, code)
        if collection_product and collection_product['status'] == 'completed' and not draft.get('product_link'):
            # Reuse the verified collection result without overwriting a saved
            # nonempty user link or writing a new draft during a read.
            draft['product_link'] = collection_product['one_link']
        from .post_thumbnail import job_status
        from .post_coupang_link import status as coupang_status
        thumbnail = {**job_status(self, code), 'ready': source['thumbnail_ready'], 'applied_text': source['cover_text']}
        suffix = '?v=' + source['media_version'] if source['media_version'] else ''
        reference_url = original_post_url(self.root, code.partition('.')[0])
        return {'shortcode': code, 'accounts': self.accounts(), 'draft': draft,
                'revision': row['revision'] if row else 0, 'updated': row['updated'] if row else None,
                'source_run_id': source['run_id'], 'source_edit_id': source['edit_id'],
                'thumbnail': thumbnail,
                'coupang_link': coupang_status(self, code),
                'collection_product': collection_product,
                'reference_url': reference_url,
                'reference_embed': reference_url + 'embed/' if reference_url and not source['media']['reference'] else None,
                'media': {key: f'/api/post-preparations/{code}/media/{key}' + (suffix if key in ('final','cover') else '') if value else None
                          for key, value in source['media'].items()}}

    def review(self, code):
        """Return the evidence for one completed video, without loading its publication draft."""
        from .reference_registry import load, standard_variant
        code = shortcode(code)
        base, _, requested = code.partition('.')
        post = load(self.root / 'reference-status.json')['posts'].get(base, {})
        variants = post.get('variants', {})
        editions = [f'{base}.{edition}' for edition in 'ABC'
                    if variants.get(edition, {}).get('state') == 'completed']
        completed = (code in editions if requested else
                     bool(editions) or post.get('production', {}).get('state') == 'completed')
        if not completed:
            raise FileNotFoundError('완성기록을 찾을 수 없습니다.')
        review_id = code if requested or not editions else f'{base}.{standard_variant(variants)}'
        source = self.source(review_id)
        suffix = '?v=' + source['media_version'] if source['media_version'] else ''
        story = None
        script_sha = None
        if inputs := source.get('_story_inputs'):
            from .story_review import build_story
            path, qa, plan = inputs
            script_sha = qa['artifacts']['script']['sha256']
            gate_path = self._file(path.parent / 'stage-gates' / 'script.end.json')
            gate = None
            if gate_path:
                try:
                    gate = json.loads(gate_path.read_text('utf-8-sig')) if gate_path.stat().st_size <= 1024 * 1024 else None
                except (OSError, ValueError):
                    pass
            try:
                story = build_story(source['spoken_text'], qa, plan, gate)
            except (ValueError, TypeError, AttributeError):
                # A missing or malformed historical annotation must not hide the video.
                pass
        from .reference_story import reference_story
        original = reference_story(self.root, base, review_id, script_sha, source['media_version'])
        return {'review_id': review_id, 'editions': editions, 'title': source['cover_text'].strip(), 'story': story,
                'reference': original,
                'script': source['spoken_text'] if source['media']['final'] else '',
                'media': {kind: f'/api/post-preparations/{review_id}/media/{kind}' + suffix
                          if source['media'][kind] else None for kind in ('final', 'cover')}}

    def completed(self):
        """All registered completions, independent of the latest ranking window.

        This is a projection of existing completion records, never a QA/state update.
        Missing local media stays visible as a completion with unavailable files.
        """
        from .reference_registry import load
        from .daily_ranking import public_production
        items = []
        for code, entry in load(self.root / 'reference-status.json')['posts'].items():
            production = public_production(code, entry.get('production', {}))
            if production['state'] != 'completed' or not production.get('completed_video_ready'):
                continue
            code = shortcode(code)
            source = self.source(code)
            reference = entry.get('reference', {})
            history = entry['production'].get('history', [])
            completed_at = next((h.get('at') for h in reversed(history) if h.get('to') == 'completed'),
                                entry['production'].get('updated_at'))
            suffix = '?v=' + source['media_version'] if source['media_version'] else ''
            items.append({'shortcode': code, 'username': reference.get('username', ''),
                          'title': source['cover_text'].strip(), 'completed_at': completed_at,
                          'production': production,
                          'media': {kind: f'/api/post-preparations/{code}/media/{kind}' + suffix
                                    if source['media'][kind] else None for kind in ('final', 'cover')}})
        return sorted(items, key=lambda item: (item['completed_at'] or '', item['shortcode']), reverse=True)

    def save(self, code, payload):
        code = shortcode(code)
        if not isinstance(payload, dict) or set(payload) != {'revision', 'draft'}:
            raise ValueError('올바른 초안이 필요합니다.')
        revision, value = payload['revision'], payload['draft']
        if type(revision) is not int or revision < 0 or not isinstance(value, dict):
            raise ValueError('올바른 초안 버전이 필요합니다.')
        fields = {'selected_accounts', 'thumbnail_options', 'selected_thumbnail', 'caption', 'pinned_comment', 'product_link'}
        if not fields <= set(value) or set(value) - fields - {'dm_message', 'dm_button_text'}:
            raise ValueError('초안의 입력 항목을 확인하세요.')
        if 'dm_message' in value and value['dm_message'] != DM_MESSAGE:
            raise ValueError('DM 안내 메시지는 지정된 고정 문구를 사용하세요.')
        if 'dm_button_text' in value:
            button = value['dm_button_text']
            if (not isinstance(button, str) or not button.strip() or len(button) > 20
                    or re.search(r'[\r\n\v\f\x1c-\x1e\x85\u2028\u2029]', button)):
                raise ValueError('DM 버튼 문구는 20자 이내 한 줄로 입력하세요.')
        accounts = value['selected_accounts']
        available_accounts = self.accounts()
        if not isinstance(accounts, list) or any(not isinstance(a, str) or a not in available_accounts for a in accounts):
            raise ValueError('등록된 업로드 계정을 선택하세요.')
        options = value['thumbnail_options']
        if not isinstance(options, dict) or set(options) != set(CHOICES):
            raise ValueError('썸네일 문구 네 개를 확인하세요.')
        if any(not isinstance(x, str) or len(x) > 120 for x in options.values()):
            raise ValueError('썸네일 문구는 120자 이내로 입력하세요.')
        if value['selected_thumbnail'] not in CHOICES:
            raise ValueError('사용할 썸네일 문구를 선택하세요.')
        for key, limit in (('caption', 2200), ('pinned_comment', 2200), ('product_link', 2048)):
            if not isinstance(value[key], str) or len(value[key]) > limit:
                raise ValueError(f'{key} 입력 길이를 확인하세요.')
        value = {**value, 'selected_accounts': [a for a in available_accounts if a in accounts]}
        dm_defaults = None
        if 'dm_button_text' not in value:
            source = self.source(code)
            dm_defaults = build_dm_copy(code, source['cover_text'] or source['script'])
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT revision, value FROM drafts WHERE shortcode=?', (code,)).fetchone()
            if (row['revision'] if row else 0) != revision:
                raise DraftConflict('다른 화면에서 초안이 변경됐어요. 입력을 복사한 뒤 다시 열어 주세요.')
            if 'dm_button_text' not in value:
                previous = json.loads(row['value']) if row else {}
                value['dm_button_text'] = previous.get('dm_button_text', dm_defaults['dm_button_text'])
            value['dm_message'] = DM_MESSAGE
            now = time.time()
            db.execute('INSERT OR REPLACE INTO drafts VALUES (?,?,?,?)',
                       (code, revision + 1, json.dumps(value, ensure_ascii=False), now))
        return {'revision': revision + 1, 'updated': now}

    def start_thumbnail(self, code, payload):
        from .post_thumbnail import start
        return start(self, shortcode(code), payload)

    def start_coupang_link(self, code, payload):
        from .post_coupang_link import start
        return start(self, shortcode(code), payload)

    def media(self, code, kind, version=None):
        code = shortcode(code)
        if kind not in ('reference', 'final', 'cover'):
            raise FileNotFoundError('영상을 찾을 수 없습니다.')
        if version and kind in ('final','cover'):
            if re.fullmatch('[a-f0-9]{64}', version):
                current = self._registered_source(code)
                if current and current['media_version'] == version and current['media'][kind]:
                    return current['media'][kind]
                raise FileNotFoundError('현재 완성 영상 파일을 확인할 수 없습니다.')
            independent = self._independent_source(code)
            if self._registered_source(code) is None and independent and independent['media_version'] == version:
                return independent['media'][kind]
            if not re.fullmatch('[a-f0-9]{32}', version):
                raise FileNotFoundError('영상을 찾을 수 없습니다.')
            with self.connect() as db:
                found = db.execute("SELECT 1 FROM thumbnail_jobs WHERE id=? AND shortcode=? AND status='completed'", (version, code)).fetchone()
            path = self._file(self.root/'post-preparations'/code/version/('final.mp4' if kind=='final' else 'cover.png'))
            if not found or not path:
                raise FileNotFoundError('영상을 찾을 수 없습니다.')
            return path
        path = self.source(code)['media'][kind]
        if path is None:
            raise FileNotFoundError('영상 파일이 아직 없습니다.')
        return path

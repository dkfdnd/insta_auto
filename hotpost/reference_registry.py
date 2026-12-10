"""Local, evidence-backed reference and production state for Hotpost videos."""

from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .reference_variants import VARIANTS, split as split_variant, variant_id
from .categories import is_clothing

KST = timezone(timedelta(hours=9))
# discarded: user decision 2026-11-16 - work dropped for good; files are kept, never resumed or reselected.
# not_selected: 사용자 결정 2026-11-24 - 사용자가 이 편을 고르지 않아 만들지 않는다. 보류(held)가 아니라
# 새 영상 시작 시 나열하지 않으며, 다시 고르면 not_selected -> in_progress로 시작한다.
STATES = {"unknown", "not_started", "in_progress", "paused", "blocked", "completed", "discarded", "not_selected"}
UNFINISHED = {"in_progress", "paused", "blocked"}
# 미완료로 세지 않고 레퍼런스 집계에서 빼는 편 상태.
SET_ASIDE = {"discarded", "not_selected"}
NOT_SELECTED_FROM = {"not_started", "paused"}
NOT_SELECTED_TO = {"in_progress", "discarded"}
FINAL_STAGE = 'deliver'  # 완료된 편의 stage는 마지막 단계로 고정한다.
SCHEMA_VERSION = 1
BLOCK_KINDS = {'source_quality', 'content_quality', 'access', 'permission', 'technical'}


def _hold_kind(current, stage, block_kind):
    if block_kind is not None and block_kind not in BLOCK_KINDS:
        raise ValueError('Unknown block kind')
    if block_kind:
        return block_kind
    current_stage = current.get('stage') or ''
    proposed_stage = stage or current_stage
    if any(value.startswith('source') for value in (current_stage, proposed_stage)):
        return 'source_quality'
    if any(value in {'script', 'voice', 'edit', 'deliver', 'final_qa'}
           for value in (current_stage, proposed_stage)):
        return 'content_quality'
    return None


def _hold_review(value, *, code, current, kind):
    """Bind a hold judgment to existing files, not prove its semantic truth.

    The record may be a section of existing source answers/manifest JSON. It
    does not require a finished source stage or authorize any continued work.
    """
    from .final_qa import digest, file_input

    def text(value, label):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f'Production hold review needs {label}')
        return value

    record_file = None
    if not isinstance(value, dict):
        if not value:
            raise ValueError('Production hold review is required; inspect existing intervals and next actions')
        try:
            record_file = file_input(value)
            value = json.loads(Path(record_file['path']).read_bytes())
        except (OSError, ValueError, TypeError) as error:
            raise ValueError('Production hold review must be an existing UTF-8 JSON record') from error
    record = value.get('hold_review', value) if isinstance(value, dict) else None
    if not isinstance(record, dict):
        raise ValueError('Production hold review must contain a record')
    for key, expected in (('video_id', code), ('task_id', current.get('task_id')),
                          ('run_id', current.get('run_id'))):
        if not expected or record.get(key) != expected:
            raise ValueError(f'Production hold review {key} differs from the current video/task/run')
    inputs = record.get('inputs')
    if not isinstance(inputs, list) or not inputs:
        raise ValueError('Production hold review needs current input files')
    bound = {}
    for item in inputs:
        if not isinstance(item, dict):
            raise ValueError('Production hold review needs input path, sha256 and role')
        path = Path(text(item.get('path'), 'input path'))
        if not path.is_absolute():
            raise ValueError('Production hold review input path must be absolute')
        try:
            actual = file_input(path)
        except (OSError, ValueError) as error:
            raise ValueError('Production hold review input file is unavailable') from error
        if actual['sha256'] != item.get('sha256'):
            raise ValueError('Production hold review input bytes changed after review')
        role = text(item.get('role'), 'input role')
        key = Path(actual['path'])
        if key in bound:
            raise ValueError('Production hold review input file is duplicated')
        bound[key] = {**actual, 'role': role}

    def evidence(rows, label, roles=None):
        if not isinstance(rows, list) or not rows:
            raise ValueError(f'Production hold review needs {label} evidence')
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError(f'Production hold review needs {label} observations')
            path = Path(text(row.get('input'), f'{label} input'))
            item = bound.get(path.resolve()) if path.is_absolute() else None
            if item is None or (roles and item['role'] not in roles):
                raise ValueError(f'Production hold review {label} evidence must refer to a bound input')
            text(row.get('location'), f'{label} location')
            text(row.get('observation'), f'{label} observation')

    if kind in {'access', 'permission', 'technical'}:
        evidence(record.get('blocker'), 'actual failure', {'failure'})
    else:
        roles = {item['role'] for item in bound.values()}
        purpose = {'script', 'brief', 'reference'} if kind == 'source_quality' else {'script'}
        if not {'source_review', 'rule'} <= roles or not purpose & roles:
            raise ValueError('Production hold review needs current script/subject, source_review and rule inputs')
        evidence(record.get('requirements'), 'current requirement', {'rule'})
        evidence(record.get('segments'), 'segment review', {'source', 'source_review'})
        alternatives = record.get('alternatives')
        if not isinstance(alternatives, list) or not alternatives:
            raise ValueError('Production hold review needs actual alternative results')
        for alternative in alternatives:
            if not isinstance(alternative, dict):
                raise ValueError('Production hold review needs actual alternative results')
            text(alternative.get('action'), 'alternative action')
            if alternative.get('outcome') not in {'ruled_out', 'unavailable'}:
                raise ValueError('Production hold review has an untried or viable alternative; inspect the next action')
            evidence(alternative.get('evidence'), 'alternative result')
        decision = record.get('main_decision')
        if not isinstance(decision, dict) or decision.get('decision') != 'hold':
            raise ValueError('Production hold review needs the main decision')
        evidence(decision.get('evidence'), 'main decision')
    if record_file and digest(record_file['path']) != record_file['sha256']:
        raise ValueError('Production hold review record changed during validation')
    for item in bound.values():
        if digest(item['path']) != item['sha256']:
            raise ValueError('Production hold review input bytes changed during validation')
    # A file hash records which existing review was used. Inline callers keep
    # their observations in history too; neither form establishes live roles.
    return {'kind': kind, **({'record': record_file} if record_file else
                            {'review': json.loads(json.dumps(record))}),
            'inputs': list(bound.values())}


class Registry(dict):
    """JSON-compatible state with a private, non-persisted read token."""


def _bytes(path):
    return path.read_bytes() if path.exists() else None


def kst_date(seconds):
    return datetime.fromtimestamp(seconds, KST).date().isoformat() if isinstance(seconds, (int, float)) and seconds > 0 else None


def load(path: Path):
    path = Path(path).resolve()
    raw = _bytes(path)
    registry = Registry(json.loads(raw) if raw is not None else
                        {"schema_version": SCHEMA_VERSION, "report": None, "posts": {}})
    if registry.get("schema_version") != SCHEMA_VERSION or not isinstance(registry.get("posts"), dict):
        raise ValueError("Unsupported reference registry; preserve it and inspect before changing")
    revision = registry.get('revision', 0)
    if type(revision) is not int or revision < 0:
        raise ValueError('Invalid reference registry revision')
    registry.source_path, registry.source_bytes = path, raw
    return registry


def save(path: Path, registry):
    from .state_lock import file_lock
    path = Path(path).resolve()
    with file_lock(path.with_name(path.name + '.lock')):
        _save_locked(path, registry)


def _save_locked(path, registry):
    if not isinstance(registry, Registry) or registry.source_path != path:
        raise ValueError('Load this reference registry before saving')
    if _bytes(path) != registry.source_bytes:
        raise ValueError('Reference registry changed; reload before saving')
    original = json.loads(registry.source_bytes) if registry.source_bytes is not None else {}
    if registry.get('revision', 0) != original.get('revision', 0):
        raise ValueError('Reference registry revision cannot be edited manually')
    path.parent.mkdir(parents=True, exist_ok=True)
    updated = dict(registry, revision=original.get('revision', 0) + 1)
    content = json.dumps(updated, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        os.replace(temp, path)
        registry['revision'] = updated['revision']
        registry.source_bytes = content.encode('utf-8')
    finally:
        temp.unlink(missing_ok=True)


@contextmanager
def transaction(path, *, expected_revision=None):
    """Serialize load, all transition checks and atomic save in one process lock."""
    from .state_lock import file_lock
    path = Path(path).resolve()
    with file_lock(path.with_name(path.name + '.lock')):
        registry = load(path)
        if expected_revision is not None and registry.get('revision', 0) != expected_revision:
            raise ValueError('Reference registry revision changed; inspect current context')
        yield registry
        _save_locked(path, registry)


def _new_production(reason, evidence=()):
    return {"state": "not_started" if evidence else "unknown", "stage": None, "task_id": None, "run_id": None,
            "owner": None, "monitor": None, "reason": reason, "evidence": list(evidence),
            "history": [], "updated_at": None}


def _variant_productions(post, code):
    """A/B/C states live beside the reference-level production, which is derived from them.

    Returns a copy; ``mark`` stores it only after every transition check passed.
    """
    variants = post.get('variants')
    if variants is None:
        state = post['production']['state']
        if state != 'not_started':
            raise ValueError(f'{code} is {state}; only an audited not_started reference can begin A/B/C production')
        evidence = f'{code} audited not_started before A/B/C production'
        return {v: _new_production('Not started', [evidence]) for v in VARIANTS}
    return dict(variants)


def standard_variant(variants):
    """완성본으로 보여 줄 편: 완료된 A, 아니면 처음 완료된 편(A가 not_selected인 레퍼런스)."""
    return next((v for v in VARIANTS if (variants.get(v) or {}).get('state') == 'completed'), VARIANTS[0])


def _summary_stage(variants, state):
    """레퍼런스 단위 요약 stage: 집계 상태를 만든 편의 stage를 `편:stage`로, 완료면 마지막 단계."""
    if state == 'completed':
        return FINAL_STAGE
    if state in {'not_started', 'unknown'} | SET_ASIDE:
        return None
    focus = next((v for v in VARIANTS if variants[v]['state'] == state), None)
    if focus is None:  # 일부 완료 뒤 다음 편 시작 전: 다음 미착수 편을 가리킨다.
        focus = next((v for v in VARIANTS if variants[v]['state'] == 'not_started'), VARIANTS[0])
    return f"{focus}:{variants[focus].get('stage') or ''}"


def _aggregate(post, code, variant, evidence, changed_at):
    """Reference state: completed when every selected variant is; a held variant holds the reference.

    discarded·not_selected 편은 계산에서 뺀다(사용자가 만들지 않기로 한 편).
    """
    states = [post['variants'][v]['state'] for v in VARIANTS]
    live = [state for state in states if state not in SET_ASIDE]
    if not live:
        state = 'discarded' if all(state == 'discarded' for state in states) else 'not_selected'
    elif all(state == 'completed' for state in live):
        state = 'completed'
    elif 'in_progress' in states:
        state = 'in_progress'
    elif 'blocked' in states:
        state = 'blocked'
    elif 'paused' in states:
        state = 'paused'
    elif all(state == 'not_started' for state in live):
        state = 'not_started'
    else:
        state = 'in_progress'  # Some variants completed, the next one has not started yet.
    current = post['production']
    updated = dict(current, variants_mode=True, updated_at=changed_at,
                   stage=_summary_stage(post['variants'], state),
                   reason=f'A/B/C: ' + ', '.join(f'{v}={s}' for v, s in zip(VARIANTS, states)))
    if state != current['state']:
        updated['state'] = state
        updated['history'] = list(current.get('history', [])) + [{
            'from': current['state'], 'to': state, 'at': changed_at, 'variant': variant,
            'evidence': evidence, 'reason': updated['reason'], 'new_over_paused': []}]
    if state == 'completed':
        # Existing publication views read one completed file per shortcode; they show the standard A,
        # or the first completed variant when A was not selected.
        standard = post['variants'][standard_variant(post['variants'])]
        for key in ('qa_evidence', 'qa_record_sha256', 'final_sha256', 'cover_sha256', 'run_id'):
            updated[key] = standard.get(key)
    post['production'] = updated


def context(registry, code):
    """Small read-only recovery view; role bindings do not prove worker liveness."""
    code, variant = split_variant(code)
    if code not in registry['posts']:
        raise ValueError(f'Unknown video ID: {code}')
    post = registry['posts'][code]
    if variant and variant not in post.get('variants', {}):
        raise ValueError(f'{code} has no A/B/C production yet')
    production = post['variants'][variant] if variant else post['production']
    video_id = variant_id(code, variant) if variant else code
    state = production['state']
    qa = {'status': 'not_recorded'}
    if state == 'completed':
        # User decision 2026-10-27: reviewed completions are final; later rule edits do not reopen them.
        qa = {'status': 'completed'}
    elif production.get('qa_evidence') and not (post.get('variants') and not variant):
        try:
            from .final_qa import validate
            result = validate(production['qa_evidence'], video_id=video_id,
                              task_id=production.get('task_id'), run_id=production.get('run_id'),
                              producer=production.get('owner'), final_sha256=production.get('final_sha256'))
            qa = {'status': 'current', 'input_binding': result['input_binding']}
        except (OSError, ValueError) as error:
            qa = {'status': 'needs_review', 'reason': str(error)}
    actions = {'unknown': 'audit_history', 'not_started': 'confirm_selection_and_bind_workers',
               'in_progress': 'verify_actual_workers_and_current_artifacts',
               'paused': 'require_explicit_resume_and_current_evidence',
               'blocked': 'check_authorized_same_run_recovery_and_new_progress_evidence',
               'completed': 'skip_completed', 'discarded': 'skip_discarded',
               'not_selected': 'skip_until_user_selects_again'}
    result = {'video_id': video_id, 'revision': registry.get('revision', 0),
              **{key: production.get(key) for key in ('state', 'stage', 'reason', 'task_id', 'run_id', 'owner', 'monitor')},
              'worker_observation': 'unverified; bound identities are not live tool observations',
              'evidence': production.get('evidence', [])[-5:], 'qa': qa,
              'next_action': actions[state], 'grants_execution_authority': False,
              'rule_paths': ['AGENTS.md', 'docs/COLLABORATION.md', 'docs/WORKFLOW.md', 'docs/REFERENCE_STATUS.md']}
    if post.get('variants') and not variant:
        result['variants'] = {v: post['variants'][v]['state'] for v in VARIANTS}
    return result


def register_unranked(registry, code, username, published_at, category, evidence):
    """Keep a reviewed fallback reference outside the daily ranking."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", code) or not re.fullmatch(r"[A-Za-z0-9_.]+", username):
        raise ValueError("A reel shortcode and its Instagram username are required")
    published = datetime.fromisoformat(published_at)
    if published.utcoffset() is None or published > datetime.now(KST):
        raise ValueError("A confirmed past publication time with timezone is required")
    if not category.strip() or is_clothing([category]) or not evidence.strip():
        raise ValueError("A non-clothing category and review evidence are required")
    existing = registry["posts"].get(code)
    if existing:
        if (existing["reference"].get("username") or "").casefold() not in {"", username.casefold()}:
            raise ValueError("Username differs from the existing reference")
        return False
    seconds = published.timestamp()
    registry["posts"][code] = {
        "video_id": code,
        "reference": {
            "username": username,
            "url": f"https://www.instagram.com/reel/{code}/",
            "published_at": seconds,
            "published_date_kst": kst_date(seconds),
            "categories": [category],
            "in_latest_report": False,
            "selection_evidence": evidence,
        },
        "production": _new_production("Existing work not yet audited"),
    }
    return True


def sync(registry, report, report_path, run_id=None):
    if report.get("is_sample"):
        raise ValueError("Sample report cannot establish live reference status")
    if not isinstance(report.get("posts"), list):
        raise ValueError("Report has no posts list")
    for entry in registry["posts"].values():
        entry["reference"]["in_latest_report"] = False
    # Preserve completed/held variants while removing newly excluded clothing
    # from current ranking and future production selection, including old reports.
    for post in report['posts']:
        if is_clothing(post.get('categories')) and post.get('shortcode') in registry['posts']:
            registry['posts'][post['shortcode']]['reference'].update(
                categories=post['categories'],
                assessment={'status': 'excluded', 'label': '의류 카테고리 제외',
                            'reasons': ['excluded_topic:clothing'], 'scope': 'category'})
    candidates = [p for p in report["posts"] if p.get("kind") == "reel" and (p.get("tier") or 0) >= 1 and p.get("shortcode")
                  and not is_clothing(p.get('categories'))]
    daily = report.get('ranking_mode') == 'views_per_follower_72h'
    # Old reports retain their historical ordering; daily snapshots span all 72 hours.
    candidates.sort(key=lambda p: p["shortcode"])
    candidates.sort(key=lambda p: (p.get("rank_score") or 0,
                                   (p.get('views') or 0) if daily else 0,
                                   p.get("taken_at") or 0), reverse=True)
    if not daily:
        candidates.sort(key=lambda p: kst_date(p.get("taken_at")) or "", reverse=True)
    ranks = {}
    for rank, post in enumerate(candidates, 1):
        code = post["shortcode"]
        day = kst_date(post.get("taken_at"))
        ranks[day] = ranks.get(day, 0) + 1
        old = registry["posts"].get(code, {})
        ref = old.get("reference", {})
        detection = post.get("hot_detected_at") or ref.get("first_hot_at")
        url = post.get("url") or f"https://www.instagram.com/reel/{code}/"
        ref.update({
            "username": post.get("username"),
            "url": url,
            "published_at": post.get("taken_at"),
            "published_date_kst": day,
            "first_hot_at": detection,
            "first_hot_date_kst": kst_date(detection),
            "rank_in_published_date": ranks[day],
            "rank_score": post.get("rank_score"),
            "tier": post.get("tier"),
            "assessment": post.get("assessment"),
            "categories": post.get('categories') or ['생활·기타'],
            "views": post.get("views"),
            "metric_status": post.get("metric_status"),
            "in_latest_report": True,
            "report_generated_at": report.get("generated_at"),
            "rank": rank if daily else None,
            "ranking_mode": report.get('ranking_mode'),
            "views_display": post.get('views_display'),
            "followers": post.get('followers'),
            "followers_display": post.get('followers_display'),
        })
        registry["posts"][code] = {
            **old,
            "video_id": code,
            "reference": ref,
            "production": old.get("production", {"state": "unknown", "stage": None, "task_id": None, "run_id": None,
                                                  "owner": None, "monitor": None, "reason": "Existing work not yet audited",
                                                  "evidence": [], "history": [], "updated_at": None}),
        }
    registry["report"] = {"path": str(report_path), "generated_at": report.get("generated_at"),
                          "collection_started_at": report.get("collection_started_at"), "run_id": run_id,
                          "candidate_count": len(candidates), "ranking_mode": report.get('ranking_mode')}
    return registry


def ranked(registry, include_old=False):
    entries = list(registry["posts"].values())
    if not include_old:
        entries = [p for p in entries if p["reference"].get("in_latest_report")
                   and not is_clothing(p['reference'].get('categories'))]
    entries.sort(key=lambda p: p["video_id"])
    daily = (registry.get('report') or {}).get('ranking_mode') == 'views_per_follower_72h'
    entries.sort(key=lambda p: (p["reference"].get("rank_score") or 0,
                                (p['reference'].get('views') or 0) if daily else 0,
                                p["reference"].get("published_at") or 0), reverse=True)
    if not daily:
        entries.sort(key=lambda p: p["reference"].get("published_date_kst") or "", reverse=True)
    return entries


def start_conflicts(registry, code=None, variant=None, variants=None):
    """새 영상 시작을 막는 진행 중 ID와 `--new-over-paused`로 모두 나열해야 할 보류 ID.

    not_selected·discarded·completed 편은 보류가 아니므로 나열하지 않는다.
    """
    others = {key: other["production"]["state"] for key, other in registry["posts"].items()
              if key != code and other["production"]["state"] in UNFINISHED
              and not is_clothing(other['reference'].get('categories'))}
    # Sibling variants are separate videos: one at a time, held ones need the same explicit choice.
    if variants is None and code in registry['posts']:
        variants = registry['posts'][code].get('variants')
    others.update({variant_id(code, v): other['state'] for v, other in (variants or {}).items()
                   if v != variant and other['state'] in UNFINISHED})
    active = sorted(key for key, value in others.items() if value == "in_progress")
    held = sorted(key for key, value in others.items() if value in {"paused", "blocked"})
    return active, held


def normalize_completed_stages(registry, changed_at=None):
    """완료된 편의 stage를 마지막 단계로 맞추고 레퍼런스 요약 stage를 다시 계산한다.

    상태·QA·이력은 바꾸지 않는다. 바뀐 편에는 원래 값을 `stage_normalized`로 남긴다.
    """
    changed_at = changed_at or datetime.now(KST).isoformat()
    changes = []
    for code, post in registry['posts'].items():
        variants = post.get('variants')
        if not variants:
            continue
        for v in VARIANTS:
            item = variants[v]
            if item['state'] == 'completed' and item.get('stage') != FINAL_STAGE:
                changes.append((variant_id(code, v), item.get('stage'), FINAL_STAGE))
                variants[v] = dict(item, stage=FINAL_STAGE,
                                   stage_normalized={'from': item.get('stage'), 'at': changed_at})
        production = post['production']
        summary = _summary_stage(variants, production['state'])
        if production.get('stage') != summary:
            changes.append((code, production.get('stage'), summary))
            post['production'] = dict(production, stage=summary)
    return changes


def mark(registry, code, state, evidence, *, expected, stage=None, task_id=None, run_id=None,
         owner=None, monitor=None, reason=None, qa_evidence=None, final_sha256=None,
         new_over_paused=(), stage_gates=None, hold_review=None, block_kind=None):
    # ``code`` is a shortcode, or SHORTCODE.A/B/C for the three productions of one reference.
    video_id = code
    code, variant = split_variant(video_id)
    if code not in registry["posts"]:
        raise ValueError(f"Unknown video ID: {code}")
    if state not in STATES or not evidence.strip():
        raise ValueError("Valid state and concrete evidence are required")
    if state == 'discarded' and not (reason or '').strip():
        raise ValueError("Discarding requires the user's decision as the reason")
    post = registry["posts"][code]
    if state == 'in_progress' and is_clothing(post['reference'].get('categories')):
        raise ValueError('Clothing category is excluded from new production')
    variants = None
    if variant:
        variants = _variant_productions(post, code)
        current = variants[variant]
    elif post.get('variants'):
        raise ValueError(f'{code} is produced as A/B/C; mark {code}.A, {code}.B or {code}.C')
    else:
        current = post["production"]
    if current["state"] != expected:
        raise ValueError(f"State changed: expected {expected}, found {current['state']}")
    if state == 'not_selected':
        if current['state'] not in NOT_SELECTED_FROM:
            raise ValueError(f"Only not_started or paused work can become not_selected, found {current['state']}")
        if not (reason or '').strip():
            raise ValueError("not_selected requires the user's selection decision as the reason")
    if current['state'] == 'not_selected' and state not in NOT_SELECTED_TO:
        raise ValueError('A not_selected video can only start again (in_progress) or be discarded')
    hold = None
    if state == 'blocked' and current['state'] == 'in_progress':
        kind = _hold_kind(current, stage, block_kind)
        if kind:
            for key, supplied in (('task_id', task_id), ('run_id', run_id),
                                  ('owner', owner), ('monitor', monitor)):
                if supplied is not None and supplied != current.get(key):
                    raise ValueError(f'Hold cannot change the bound {key}')
            hold = _hold_review(hold_review, code=video_id, current=current, kind=kind)
    if state == "in_progress":
        if not all((task_id or current.get("task_id"), run_id or current.get("run_id"),
                    owner or current.get("owner"), monitor or current.get("monitor"))):
            raise ValueError("Starting production requires task/run and separate owner/monitor")
        if (owner or current.get("owner")) == (monitor or current.get("monitor")):
            raise ValueError("Producer and monitor must be distinct")
        active, held = start_conflicts(registry, code, variant, variants)
        if active:
            raise ValueError(f"Another video is in progress: {', '.join(active)}")
        held = set(held)
        if held and held != set(new_over_paused):
            raise ValueError("Explicit new-over-paused decision must name every held video ID")
        if held and not reason:
            raise ValueError("Record the user's explicit new-over-paused decision and reason")
    if state == "completed":
        if not qa_evidence or not final_sha256 or not re.fullmatch(r"[0-9a-fA-F]{64}", final_sha256):
            raise ValueError("Completion requires final QA evidence and final file SHA-256")
        if current["state"] != "in_progress":
            raise ValueError("Only the current in-progress video can be completed")
        if not all(current.get(key) for key in ("task_id", "run_id", "owner", "monitor")):
            raise ValueError("Completion requires the bound task/run and producer/monitor")
        if current["owner"] == current["monitor"]:
            raise ValueError("Producer and monitor must be distinct")
        for key, supplied in (("task_id", task_id), ("run_id", run_id), ("owner", owner), ("monitor", monitor)):
            if supplied is not None and supplied != current[key]:
                raise ValueError(f"Completion cannot change the bound {key}")
        from .final_qa import validate
        qa = validate(qa_evidence, video_id=video_id, task_id=current["task_id"],
                      run_id=current["run_id"], producer=current["owner"],
                      final_sha256=final_sha256)
        if qa['schema_version'] != 2:
            raise ValueError('New completion requires file-bound final QA schema_version=2')
        _require_stage_gates(current, video_id, stage_gates, qa['video']['sha256'])
    changed_at = datetime.now(KST).isoformat()
    updated = dict(current)
    if state == 'completed':
        stage = FINAL_STAGE  # 완료는 전달 관문 뒤에만 기록되므로 stage를 실제 마지막 단계로 맞춘다.
    updated.update({"state": state, "stage": stage if stage is not None else current.get("stage"),
                    "task_id": task_id or current.get("task_id"), "run_id": run_id or current.get("run_id"),
                    "owner": owner or current.get("owner"), "monitor": monitor or current.get("monitor"),
                    "reason": reason, "evidence": list(current.get("evidence", [])) + [evidence],
                    "history": list(current.get("history", [])) + [{
                        "from": expected, "to": state, "at": changed_at,
                        "evidence": evidence, "reason": reason,
                        "new_over_paused": sorted(new_over_paused),
                    }],
                    "updated_at": changed_at})
    if new_over_paused:
        updated["new_over_paused"] = sorted(new_over_paused)
    if hold:
        updated['history'][-1]['hold_review'] = hold
    if state == "completed":
        updated["qa_evidence"] = qa["record_path"]
        updated["qa_record_sha256"] = qa["record_sha256"]
        updated["final_sha256"] = qa["video"]["sha256"]
        updated["cover_sha256"] = qa["cover"]["sha256"]
    if variant:
        post['variants'] = {**variants, variant: updated}
        _aggregate(post, code, variant, evidence, changed_at)
    else:
        post["production"] = updated
    return registry


def _require_stage_gates(current, code, gates, video_sha256):
    from . import stage_gate
    starts = [item['at'] for item in current.get('history', []) if item.get('to') == 'in_progress']
    if starts and datetime.fromisoformat(starts[0]) < stage_gate.REQUIRED_SINCE:
        return  # started before stage gates; finish on the original path
    if not gates:
        raise ValueError('Completion requires the task stage-gates directory (--stage-gates)')
    identity = {'video_id': code, 'task_id': current['task_id'], 'run_id': current['run_id']}
    stage_gate.require_complete(gates, identity)
    delivered = stage_gate.verify_end(gates, 'deliver', identity)['outputs']['delivery_receipt']
    if video_sha256 not in {item['sha256'] for item in delivered}:
        raise ValueError('Final QA video is not the delivered stage output')


def _default_data_path(name):
    """Unset paths follow the settings data_dir (workroom aware), not whatever folder we run in.

    The historical relative spelling is kept when it already names the same file, so the
    report path recorded by `sync` stays byte-identical for the existing setup.
    """
    from .config import load_settings
    path = load_settings(create_dirs=False).data_dir / name
    legacy = Path("data") / name
    return legacy if legacy.resolve() == path.resolve() else path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, default=None,
                        help="Default: reference-status.json in the settings data folder")
    sub = parser.add_subparsers(dest="command", required=True)
    sync_cmd = sub.add_parser("sync")
    sync_cmd.add_argument("--report", type=Path, default=None,
                          help="Default: report.json in the settings data folder")
    sync_cmd.add_argument("--run-id")
    unranked = sub.add_parser("register-unranked", help="Record a reviewed reel outside the performance ranking")
    unranked.add_argument("video_id")
    unranked.add_argument("--username", required=True)
    unranked.add_argument("--published-at", required=True)
    unranked.add_argument("--category", required=True)
    unranked.add_argument("--evidence", required=True)
    listing = sub.add_parser("list")
    listing.add_argument("--all", action="store_true")
    listing.add_argument("--report", type=Path, help="Merge this report in memory without changing the registry")
    show = sub.add_parser("show")
    show.add_argument("video_id")
    show.add_argument("--report", type=Path, help="Merge this report in memory without changing the registry")
    recovery = sub.add_parser('context', help='Read-only compact recovery; never resume work')
    recovery.add_argument('video_id')
    next_cmd = sub.add_parser('next', help='Read-only next production candidate/state audit')
    next_cmd.add_argument('--report', type=Path)
    held_cmd = sub.add_parser('held', help='Read-only: IDs a new start must name with --new-over-paused')
    held_cmd.add_argument('video_id', nargs='?', help='The video about to start (SHORTCODE or SHORTCODE.A/B/C)')
    sub.add_parser('normalize-stages', help='Set completed variants to the final stage and recompute summaries')
    change = sub.add_parser("mark")
    change.add_argument("video_id", help="Shortcode, or SHORTCODE.A/B/C for one of a reference's three productions")
    change.add_argument("--state", required=True, choices=sorted(STATES))
    change.add_argument("--expected-state", required=True, choices=sorted(STATES))
    change.add_argument("--evidence", required=True)
    for key in ("stage", "task_id", "run_id", "owner", "monitor", "reason", "qa_evidence", "final_sha256",
                "stage_gates", "hold_review"):
        change.add_argument("--" + key.replace("_", "-"))
    change.add_argument('--block-kind', choices=sorted(BLOCK_KINDS),
                        help='Cause of a current hold; access/permission/technical also require bound failure evidence')
    change.add_argument("--new-over-paused", action="append", default=[])
    change.add_argument('--expected-revision', type=int)
    args = parser.parse_args(argv)
    if args.registry is None:
        args.registry = _default_data_path("reference-status.json")
    if args.command == "sync" and args.report is None:
        args.report = _default_data_path("report.json")
    registry = load(args.registry)
    if args.command == "sync":
        report = json.loads(args.report.read_text(encoding="utf-8"))
        with transaction(args.registry) as registry:
            sync(registry, report, args.report, args.run_id)
        print(f"Synced {registry['report']['candidate_count']} hot reels; production states preserved")
    elif args.command == "register-unranked":
        with transaction(args.registry) as registry:
            created = register_unranked(registry, args.video_id, args.username, args.published_at,
                                       args.category, args.evidence)
        print(f"{args.video_id}: {'registered outside the ranking' if created else 'existing reference preserved'}")
    elif args.command == 'context':
        print(json.dumps(context(registry, args.video_id), ensure_ascii=False, indent=2))
    elif args.command == 'held':
        code, variant = split_variant(args.video_id) if args.video_id else (None, None)
        active, held = start_conflicts(registry, code, variant)
        print(json.dumps({'in_progress': active, 'held': held}, ensure_ascii=False))
    elif args.command == 'normalize-stages':
        with transaction(args.registry) as registry:
            changes = normalize_completed_stages(registry)
        for video_id, before, after in changes:
            print(f"{video_id}\tstage {before!r} -> {after!r}")
        print(f"Normalized {len(changes)} stage values; states, QA and history preserved")
    elif args.command == "list":
        if args.report:
            sync(registry, json.loads(args.report.read_text(encoding="utf-8")), args.report)
        for item in ranked(registry, args.all):
            ref, prod = item["reference"], item["production"]
            print(f"{item['video_id']}\t{ref.get('published_date_kst') or '?'}\t#{ref.get('rank') or ref.get('rank_in_published_date') or '?'}"
                  f"\t{ref.get('rank_score') or '?'}\t{prod['state']}\t{(ref.get('assessment') or {}).get('status', '?')}")
    elif args.command == 'next':
        if args.report:
            sync(registry, json.loads(args.report.read_text('utf-8')), args.report)
        from .daily_ranking import select_next
        print(json.dumps(select_next(registry), ensure_ascii=False))
    elif args.command == "show":
        if args.report:
            sync(registry, json.loads(args.report.read_text(encoding="utf-8")), args.report)
        if args.video_id not in registry["posts"]:
            raise SystemExit(f"Unknown video ID: {args.video_id}")
        print(json.dumps(registry["posts"][args.video_id], ensure_ascii=False, indent=2))
    else:
        with transaction(args.registry, expected_revision=args.expected_revision) as registry:
            mark(registry, args.video_id, args.state, args.evidence, expected=args.expected_state,
                 stage=args.stage, task_id=args.task_id, run_id=args.run_id, owner=args.owner,
                 monitor=args.monitor, reason=args.reason, qa_evidence=args.qa_evidence,
                 final_sha256=args.final_sha256, new_over_paused=args.new_over_paused,
                 stage_gates=args.stage_gates, hold_review=args.hold_review, block_kind=args.block_kind)
        print(f"{args.video_id}: {args.expected_state} -> {args.state}")


if __name__ == "__main__":
    main()

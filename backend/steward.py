"""Kâhya: a background agent that keeps GabiOS in order.

Jobs, each small and bounded per run:
  inbox     - decides the review items the rule engine left for a human (Claude Opus 5.6)
  projects  - fills empty project cards (purpose, next step, state) from recent work
  duplicates- finds repeated valid records inside one project and keeps one; a project is looked at again only
              after its records changed

Every change is written to steward_actions with the values before and after, so the
interface can show what the steward did and undo any single action. It never edits
text the user wrote: only empty fields and records that nobody has decided on yet.
"""
import json
import threading
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Body, HTTPException
from . import claude_client
from .readcache import answer
from .claude_client import ClaudeError
from .core import now, source_time, Conflict, unpack
from .sources import digest, words

router = APIRouter(prefix='/api/steward')
STORE = None
MODEL = claude_client.MODEL
STATE = {'running': False, 'job': None, 'last_run': None, 'last_error': None, 'next_run': None, 'projects_pending': 0}
_wake = threading.Event()
INTERVAL = 3 * 3600
CARD_REST = timedelta(hours=24)

INBOX_SYSTEM = (
    'You curate the long-term memory that AI coding agents read before working for one person. A record is '
    'worth keeping only if it is a durable rule, preference or decision that should shape future work (for '
    'that project, or in general). One-off task instructions, questions, status updates, plans for a single '
    'session and vague fragments are not memory. Decide each record. Answer with a JSON array only: '
    '[{"id": "...", "verdict": "approve" | "dismiss", "kind": "Karar" | "Tercih" | "Kural" | "Plan", '
    '"title": "clean Turkish title, max 80 chars", "reason": "one short Turkish sentence"}]. '
    'When approving, write a clean title that states the rule plainly; do not invent content.'
)
PROJECT_SYSTEM = (
    'You maintain a project card for one person\'s personal workspace. From the titles and opening messages of '
    'their recent AI agent sessions, infer what the project is for and what the next concrete step looks like. '
    'Be factual and modest; never invent features or deadlines. When a current card is given, keep what is still true '
    'and update what the recent sessions and files have changed. Answer with JSON only: '
    '{"purpose": "one Turkish sentence", "next_step": "one short Turkish sentence or empty string", '
    '"state": "active" | "paused" | "completed" | "planned"}'
)
DUPLICATE_SYSTEM = (
    'You find duplicate records in a memory list for one project. Two records are duplicates only if they '
    'state the same rule or decision; different details or scopes are not duplicates. Answer with JSON only: '
    '{"groups": [{"keep": "id of the clearest, most complete record", "drop": ["ids"], "reason": "one short Turkish sentence"}]}. '
    'Return {"groups": []} when there are none.'
)


def setup(store):
    global STORE
    STORE = store
    with store.lock:
        store.db.execute('''CREATE TABLE IF NOT EXISTS steward_actions(
            id INTEGER PRIMARY KEY, at TEXT, job TEXT, target_id TEXT, target_title TEXT, action TEXT, reason TEXT,
            before TEXT, after TEXT, undone_at TEXT)''')
        store.db.execute('CREATE INDEX IF NOT EXISTS steward_actions_at ON steward_actions(at)')
        store.db.commit()
        STATE['last_run'] = store.db.execute("SELECT max(at) FROM events WHERE type='steward_run'").fetchone()[0]
        store.watch('steward_actions')
    threading.Thread(target=worker, name='steward', daemon=True).start()


def tell(**changes):
    """What the steward is doing; an open page hears about it."""
    STATE.update(changes)
    STORE.changed('steward')


def settings():
    path = STORE.base / 'steward-settings.json'
    try:
        return {'auto': True, **json.loads(path.read_text(encoding='utf-8'))}
    except (OSError, ValueError):
        return {'auto': True}


def log(job, note, action, reason, before, after):
    """Keep what was done so that it can be undone; the number of the entry."""
    with STORE.lock:
        entry = STORE.db.execute('INSERT INTO steward_actions(at,job,target_id,target_title,action,reason,before,after) VALUES(?,?,?,?,?,?,?,?)',
                         (now(), job, note['id'], note.get('title', '')[:160], action, reason[:400],
                          json.dumps(before, ensure_ascii=False), json.dumps(after, ensure_ascii=False))).lastrowid
        STORE.db.commit()
        return entry


def put(note_id, changes, reason):
    """Apply a field-level change through the normal revisioned store."""
    current = STORE.note(note_id)
    history = [{'text': 'Kâhya: ' + reason, 'time': now(), 'actor': 'Kâhya'}, *current.get('history', [])]
    return STORE.put_note({'id': note_id, **changes, 'history': history}, expected=current.get('revision', 1), actor='Kâhya')


# ---- jobs -------------------------------------------------------------------------
def inbox_job(limit=20):
    notes = [STORE.note(n['id']) for n in [n for n in STORE.records(archived=False) if n.get('status') == 'İncelemede' and not n.get('entity_type')
             and not n.get('archived') and not n.get('triage_locked') and n.get('reviewed_by') not in ('user', 'steward')][:limit]]
    if not notes:
        return 0
    payload = [{'id': n['id'], 'project': n.get('project'), 'title': n.get('title', '')[:160], 'text': (n.get('quote') or n.get('body', ''))[:900],
                'sources': len(n.get('sources', [])), 'rule_engine_note': (n.get('triage') or {}).get('reason', '')} for n in notes]
    decisions, _ = claude_client.ask_json(json.dumps(payload, ensure_ascii=False), INBOX_SYSTEM, MODEL)
    by_id = {n['id']: n for n in notes}
    changed = 0
    for d in decisions if isinstance(decisions, list) else []:
        note = by_id.get(d.get('id'))
        if not note or d.get('verdict') not in ('approve', 'dismiss'):
            continue
        reason = str(d.get('reason') or '').strip() or 'Kâhya kararı'
        before = {k: note.get(k) for k in ('status', 'kind', 'title', 'excluded_curation', 'exclude_reason', 'reviewed_by')}
        if d['verdict'] == 'approve':
            after = {'status': 'Geçerli', 'reviewed_by': 'steward', 'kind': d.get('kind') if d.get('kind') in ('Karar', 'Tercih', 'Kural', 'Plan') else note.get('kind'),
                     'title': (str(d.get('title') or '').strip() or note['title'])[:180]}
        else:
            after = {'excluded_curation': True, 'exclude_reason': reason, 'reviewed_by': 'steward'}
        try:
            put(note['id'], {**after, 'triage': {**(note.get('triage') or {}), 'verdict': d['verdict'], 'reason': reason, 'by': 'Kâhya', 'at': now()}}, reason)
        except (Conflict, KeyError):
            continue
        log('inbox', note, d['verdict'], reason, before, after)
        changed += 1
    return changed


def folder_snapshot(path):
    """What a reader sees first in a project folder: its README and top-level layout."""
    from pathlib import Path as _Path
    folder = _Path(path) if path else None
    if not folder or not folder.is_dir():
        return {}
    entries = sorted(p.name + ('/' if p.is_dir() else '') for p in folder.iterdir() if not p.name.startswith('.'))[:40]
    readme = next((p for p in folder.iterdir() if p.is_file() and p.name.lower().startswith('readme')), None)
    text = ''
    if readme:
        try:
            text = readme.read_text(encoding='utf-8', errors='replace')[:1800]
        except OSError:
            pass
    return {'entries': entries, 'readme': text}


def project_job(limit=6):
    """Fill empty project cards and keep the steward's own cards current as work moves on."""
    from .projects import stats as project_stats
    stats = project_stats()['projects']
    projects = [n for n in STORE.records() if n.get('entity_type') == 'project' and not n.get('archived')]
    rested = (datetime.now(timezone.utc) - CARD_REST).isoformat()

    def due(project):
        props = project.get('properties') or {}
        info = stats.get(project['title'], {})
        if props.get('steward_locked') or not (info.get('conversations') or info.get('folder')):
            return False
        if not props.get('purpose'):
            return True
        # Only cards the steward wrote, only when there was activity after it wrote them, and each at most once a day:
        # a project that is being worked on always has newer activity.
        written = (props.get('filled') or {}).get('at') or ''
        return bool(props.get('filled')) and written < rested and (info.get('last_activity') or '') > written

    todo = sorted((p for p in projects if due(p)), key=lambda p: stats.get(p['title'], {}).get('last_activity') or '', reverse=True)
    tell(projects_pending=max(0, len(todo) - limit))
    changed = 0
    for project in todo[:limit]:
        info = stats.get(project['title'], {})
        db = STORE.reader()
        # What the person said tells more than the orders their scripts gave. Every agent writes its times in its own form, so the newest
        # are not found by their letters.
        rows = db.execute("""select hash,title,last_at,held='person' own from conversations join conversation_links using(agent,session_id)
            where conversations.project=?""", (project['title'],)).fetchall()
        sessions = []
        for r in sorted(rows, key=lambda r: (r['own'], source_time(r['last_at'])), reverse=True)[:12]:
            messages = db.execute('select messages from conversations where hash=?', (r['hash'],)).fetchone()
            mine = words(unpack(messages[0])) if messages else []
            mine = mine or ['']
            sessions.append({'title': (r['title'] or '')[:120], 'opening': mine[0][:400], 'latest_request': mine[-1][:300] if len(mine) > 1 else ''})
        props = dict(project.get('properties') or {})
        filled = props.get('filled') or {}
        prompt = json.dumps({'project': project['title'], 'today': datetime.now(timezone.utc).date().isoformat(),
                             'last_activity': info.get('last_activity'), 'folder': folder_snapshot(info.get('folder')),
                             'sessions': sessions, 'current_card': {k: props.get(k, '') for k in ('purpose', 'next_step', 'state')}}, ensure_ascii=False)
        card, _ = claude_client.ask_json(prompt, PROJECT_SYSTEM, MODEL)
        before = {k: props.get(k, '') for k in ('purpose', 'next_step', 'state')}
        updates = {}
        for key, limit_chars in (('purpose', 600), ('next_step', 400)):
            value = str(card.get(key) or '').strip()[:limit_chars]
            current = props.get(key) or ''
            # Write empty fields, or fields that still hold what the steward wrote last time.
            if value and value != current and (not current or current == filled.get(key)):
                updates[key] = value
        state = card.get('state')
        if state in ('active', 'paused', 'completed', 'planned') and state != props.get('state') and props.get('state', 'unknown') in ('unknown', filled.get('state')):
            updates['state'] = state
        stamp = now()
        new_filled = {**{k: (updates.get(k) if k in updates else filled.get(k, props.get(k, ''))) for k in ('purpose', 'next_step', 'state')}, 'at': stamp}
        if not updates:
            # Nothing changed, but remember that the card was checked against this activity.
            put(project['id'], {'properties': {**props, 'filled': new_filled, 'filled_by': props.get('filled_by') or 'Kâhya'}}, 'Proje kartı kontrol edildi; değişiklik yok.')
            continue
        reason = 'Proje kartı son hareketlere göre güncellendi.' if props.get('purpose') else 'Proje kartı konuşmalardan dolduruldu.'
        try:
            put(project['id'], {'properties': {**props, **updates, 'filled_by': 'Kâhya', 'filled': new_filled}}, reason)
        except (Conflict, KeyError):
            continue
        log('projects', project, 'fill_project', reason, before, updates)
        changed += 1
    return changed


def duplicate_job():
    """One project per run, the one with the most records first. Asking about records that did not change costs money for nothing."""
    by_project = {}
    for n in STORE.records(archived=False):
        if not n.get('entity_type') and n.get('status') == 'Geçerli' and not n.get('archived'):
            by_project.setdefault(n.get('project', ''), []).append(n)
    memo = STORE.base / 'steward-checked.json'
    try:
        checked = json.loads(memo.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        checked = {}

    def content(items):
        return digest(json.dumps(sorted([n['id'], n['title'][:140], n.get('body', '')[:300]] for n in items), ensure_ascii=False))

    due = [p for p, items in by_project.items() if len(items) >= 4 and checked.get(p) != content(items[:80])]
    if not due:
        return 0
    project = max(due, key=lambda p: len(by_project[p]))
    items = by_project[project][:80]
    payload = [{'id': n['id'], 'title': n['title'][:140], 'text': n.get('body', '')[:300], 'sources': n.get('sources_total', 0)} for n in items]
    result, _ = claude_client.ask_json(json.dumps({'project': project, 'records': payload}, ensure_ascii=False), DUPLICATE_SYSTEM, MODEL)
    ids = {n['id']: n for n in items}
    changed = 0
    for group in (result.get('groups') or []) if isinstance(result, dict) else []:
        keep = group.get('keep')
        if keep not in ids:
            continue
        for drop in group.get('drop') or []:
            if drop not in ids or drop == keep:
                continue
            note = ids[drop]
            reason = str(group.get('reason') or 'Aynı kararın tekrarı.')
            try:
                put(drop, {'superseded_by': keep}, f'{reason} ({keep} tutuldu)')
            except (Conflict, KeyError):
                continue
            log('duplicates', note, 'merge', reason, {'superseded_by': None}, {'superseded_by': keep})
            del ids[drop]
            changed += 1
    checked = {**{p: mark for p, mark in checked.items() if p in by_project}, project: content(ids.values())}
    memo.write_text(json.dumps(checked, ensure_ascii=False), encoding='utf-8')
    return changed


JOBS = (('inbox', inbox_job), ('projects', project_job), ('duplicates', duplicate_job))


def run_once(only=None):
    summary = {}
    tell(running=True)
    try:
        for name, job in JOBS:
            if only and name != only:
                continue
            tell(job=name)
            try:
                summary[name] = job()
            except ClaudeError as error:
                summary[name] = f'hata: {error}'
                STATE['last_error'] = str(error)
                if 'ulaşılamadı' in str(error) or 'bulunamadı' in str(error):
                    break
        STATE['last_run'] = now()
        STORE.event('steward_run', summary)
        return summary
    finally:
        tell(running=False, job=None)


def worker():
    _wake.wait(300)  # Let the first scan and triage settle after start-up.
    while True:
        _wake.clear()
        if settings().get('auto') and claude_client.routes():
            try:
                run_once()
            except Exception as error:  # noqa: BLE001 - the steward must outlive any single failure
                tell(last_error=str(error)[:300], running=False)
        # While cards are still waiting, come back soon instead of after the full interval.
        pause = 900 if STATE.get('projects_pending') else INTERVAL
        tell(next_run=(datetime.now(timezone.utc) + timedelta(seconds=pause)).isoformat())
        _wake.wait(pause)


# ---- API --------------------------------------------------------------------------
@router.get('')
def overview_answer(limit: int = 80):
    return answer(STORE, ('steward', limit), ('steward_actions', 'steward', 'drawing'), lambda: overview(limit))


def overview(limit=80):
    db = STORE.reader()
    rows = [dict(r) for r in db.execute('SELECT * FROM steward_actions ORDER BY id DESC LIMIT ?', (max(1, min(limit, 300)),))]
    counts = {r[0]: r[1] for r in db.execute('SELECT action,count(*) FROM steward_actions WHERE undone_at IS NULL GROUP BY action')}
    for r in rows:
        r['before'] = json.loads(r['before'] or '{}')
        r['before'].pop('undo', None)  # everything it takes to undo this can be long, and only undo() needs it
        r['after'] = json.loads(r['after'] or '{}')
    return {'state': {**STATE, 'auto': settings().get('auto'), 'model': MODEL, 'interval_hours': INTERVAL // 3600}, 'claude': claude_client.status(), 'counts': counts, 'actions': rows}


@router.post('/run')
def run_now(data: dict = Body(default={})):
    if STATE['running']:
        raise HTTPException(409, 'Kâhya şu anda çalışıyor.')
    if not claude_client.routes():
        raise HTTPException(503, 'Claude ulaşılamıyor: API anahtarı yok ve Claude oturumu bulunamadı.')
    threading.Thread(target=run_once, args=(data.get('job'),), daemon=True, name='steward-manual').start()
    return {'started': True}


@router.post('/settings')
def update(data: dict = Body(...)):
    current = settings()
    if 'auto' in data:
        current['auto'] = bool(data['auto'])
    (STORE.base / 'steward-settings.json').write_text(json.dumps(current), encoding='utf-8')
    STORE.changed('steward')
    return overview(1)['state']


@router.post('/actions/{action_id}/undo')
def undo(action_id: int):
    with STORE.lock:
        row = STORE.db.execute('SELECT * FROM steward_actions WHERE id=?', (action_id,)).fetchone()
    if not row:
        raise HTTPException(404, 'İşlem bulunamadı.')
    if row['undone_at']:
        raise HTTPException(409, 'Bu işlem zaten geri alındı.')
    before = json.loads(row['before'] or '{}')
    try:
        note = STORE.note(row['target_id'])
        if before.get('undo'):
            from .projects import take_back
            take_back(before['undo'])
            changes = {}
        elif row['action'] == 'fill_project':
            props = dict(note.get('properties') or {})
            for key, value in before.items():
                props[key] = value
            # The user's undo is final: the steward stops managing this card.
            props.pop('filled_by', None)
            props.pop('filled', None)
            props['steward_locked'] = True
            changes = {'properties': props}
        else:
            changes = {**before, 'triage_locked': True}
        if changes:
            put(row['target_id'], changes, 'Kâhya işlemi kullanıcı tarafından geri alındı.')
    except KeyError:
        raise HTTPException(404, 'Kayıt artık yok.')
    except Conflict as error:
        raise HTTPException(409, str(error))
    with STORE.lock:
        STORE.db.execute('UPDATE steward_actions SET undone_at=? WHERE id=?', (now(), action_id))
        STORE.db.commit()
    return {'undone': action_id}

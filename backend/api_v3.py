"""Lean read models for the interface. Bodies and evidence are loaded per record, never in bulk."""
import json
import os
import re
import sqlite3
import threading
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Body
from .calendar_index import day_sessions, message_days, sessions_by_id
from .core import ISTANBUL, Conflict, fold, source_time, validity
from . import triage
from .readcache import answer, fresh, remember
from .paths import ROOT as _ROOT, owner_name

CLI_COMMAND = '& "{}" "{}" context "<proje ve görev>"'.format(_ROOT / '.venv' / 'Scripts' / 'python.exe', _ROOT / 'scripts' / 'memory_cli.py')

router = APIRouter(prefix='/api/v3')
STORE = None
EXCERPT = 280
SORTS = {'updated': lambda n: n.get('updatedAt') or '', 'created': lambda n: n.get('createdAt') or n.get('date') or '',
         'title': lambda n: n.get('title', '').casefold()}


def setup(store):
    global STORE
    STORE = store


def lifecycle(n):
    if n.get('archived'):
        return 'archived'
    if n.get('superseded_by'):
        return 'superseded'
    if n.get('excluded_curation'):
        return 'excluded'
    return 'current'


def lean(n):
    body = n.get('body') or ''
    return {
        'id': n['id'], 'title': n.get('title', ''), 'excerpt': body[:EXCERPT], 'truncated': len(body) > EXCERPT,
        'project': n.get('project', ''), 'kind': n.get('kind', 'Not'), 'status': n.get('status', 'Taslak'),
        'updatedAt': n.get('updatedAt'), 'createdAt': n.get('createdAt') or n.get('date'), 'revision': n.get('revision', 1),
        'tags': n.get('tags', []), 'sources_total': n.get('sources_total', 0), 'validity': n.get('validity') or validity(n),
        'lifecycle': lifecycle(n), 'pinned': bool(n.get('pinned')), 'origin': n.get('origin', ''),
        'agent': next((s.get('agent') for s in n.get('sources', []) if s.get('agent')), n.get('author', '')),
        'reviewed_by': n.get('reviewed_by', ''), 'superseded_by': n.get('superseded_by'),
        'triage': {k: n['triage'].get(k) for k in ('verdict', 'reason', 'score', 'undone_at')} if n.get('triage') else None,
    }


def rows():
    """Every record as the lists show it, next to its searchable text."""
    return remember(STORE, 'record-rows', ('notes',), lambda: [
        (lean(n), fold(' '.join([n.get('title', ''), n.get('body') or '', n.get('project', ''), ' '.join(n.get('tags', []))])))
        for n in STORE.records() if not n.get('entity_type')])


@router.get('/overview')
def overview_answer():
    return answer(STORE, 'overview', ('notes', 'conversations', 'relationships'), overview)


def overview():
    notes = STORE.records()
    records = [n for n in notes if not n.get('entity_type') and lifecycle(n) == 'current']
    tasks = [n for n in notes if n.get('entity_type') == 'task' and not n.get('archived')]
    projects = [n for n in notes if n.get('entity_type') == 'project' and not n.get('archived')]
    agents = {}
    for r in STORE.sessions():
        item = agents.setdefault(r['agent'], {'agent': r['agent'], 'conversations': 0, 'last_capture': ''})
        item['conversations'] += 1
        item['last_capture'] = max(item['last_capture'], r['updated'] or '')
    agents = sorted(agents.values(), key=lambda a: -a['conversations'])
    contradictions = STORE.reader().execute("select count(*) from relationships where type='contradicts'").fetchone()[0]
    conversations = sum(a['conversations'] for a in agents)
    task_status = lambda t: t.get('properties', {}).get('status')
    return {
        'agents': agents,
        'counts': {
            'records': len(records), 'valid': sum(n['status'] == 'Geçerli' for n in records),
            'review': sum(n['status'] == 'İncelemede' for n in records), 'drafts': sum(n['status'] == 'Taslak' for n in records),
            'conversations': conversations, 'projects': len(projects), 'contradictions': contradictions,
            'open_tasks': sum(task_status(t) in ('todo', 'doing', 'blocked') for t in tasks),
            'blocked_tasks': sum(task_status(t) == 'blocked' for t in tasks),
        },
        'projects': sorted({n.get('project', '') for n in records} - {''}),
        'vault': str(STORE.vault),
        'cli_command': CLI_COMMAND,
        'owner_name': owner_name(),
    }


@router.get('/records')
def records_answer(q: str = '', status: str = '', kind: str = '', project: str = '', agent: str = '',
                   lifecycle_filter: str = Query('current', alias='lifecycle'), pinned: bool = False,
                   sort: str = 'updated', offset: int = 0, limit: int = Query(50, ge=1, le=1000)):
    if sort not in SORTS:
        raise HTTPException(422, 'Desteklenmeyen sıralama.')
    args = (q, status, kind, project, agent, lifecycle_filter, pinned, sort, offset, limit)
    return answer(STORE, ('records', *args), ('notes',), lambda: records(*args))


def records(q='', status='', kind='', project='', agent='', lifecycle_filter='current', pinned=False, sort='updated', offset=0, limit=50):
    words, project = [w for w in re.findall(r'\w+', fold(q)) if len(w) > 1], STORE.project_name(project) or project
    items, facets = [], {'kind': {}, 'project': {}, 'status': {}, 'lifecycle': {}}
    for row, text in rows():
        facets['lifecycle'][row['lifecycle']] = facets['lifecycle'].get(row['lifecycle'], 0) + 1
        if lifecycle_filter != 'all' and row['lifecycle'] != lifecycle_filter:
            continue
        if words and not all(w in text for w in words):
            continue
        if pinned and not row['pinned']:
            continue
        if agent and row['agent'] != agent:
            continue
        for key in ('kind', 'project', 'status'):
            facets[key][row[key]] = facets[key].get(row[key], 0) + 1
        if (status and row['status'] != status) or (kind and row['kind'] != kind) or (project and row['project'] != project):
            continue
        items.append(row)
    items.sort(key=lambda r: SORTS[sort](r), reverse=sort != 'title')
    if sort != 'title':
        items.sort(key=lambda r: not r['pinned'])
    return {'items': items[offset:offset + limit], 'total': len(items), 'offset': offset, 'limit': limit, 'facets': facets}


@router.get('/records/{identifier}')
def record_answer(identifier: str, sources: int = Query(40, ge=0, le=500)):
    return answer(STORE, ('record', identifier, sources), ('notes', 'conversations', 'relationships'), lambda: record(identifier, sources))


def record(identifier, sources=40):
    db = STORE.reader()

    def note(key):
        row = db.execute('select data from notes where id=?', (key,)).fetchone()
        if not row:
            raise KeyError(key)
        return json.loads(row[0])

    try:
        n = note(identifier)
    except KeyError:
        raise HTTPException(404, 'Kayıt bulunamadı')
    all_sources = n.get('sources', [])
    shown = []
    for s in all_sources[:sources]:
        item = {k: v for k, v in s.items() if k != 'path' or not str(v).startswith('gabios://')}
        if s.get('conversation'):
            alias = db.execute('select target from conversation_aliases where hash=?', (s['conversation'],)).fetchone()
            current = alias[0] if alias else s['conversation']
            row = db.execute('select title,created,project from conversations where hash=?', (current,)).fetchone()
            item['conversation'] = current
            if row:
                item['conversation_title'] = row['title']
                item['conversation_created'] = row['created']
        shown.append(item)
    relations = [dict(r) for r in db.execute('select * from relationships where from_id=? or to_id=? order by updated desc', (identifier, identifier))]
    linked = {}
    for rel in relations:
        other = rel['to_id'] if rel['from_id'] == identifier else rel['from_id']
        try:
            o = note(other)
            linked[other] = {'id': other, 'title': o.get('title', ''), 'kind': o.get('kind', ''), 'status': o.get('status', ''), 'project': o.get('project', '')}
        except KeyError:
            linked[other] = {'id': other, 'title': other, 'missing': True}
    revisions = db.execute('select count(*) from note_revisions where note_id=?', (identifier,)).fetchone()[0]
    result = {k: v for k, v in n.items() if k not in ('sources', 'content_key', '_revision_actor')}
    result.update(sources=shown, sources_total=len(all_sources), history=n.get('history', [])[:30], history_total=len(n.get('history', [])),
                  validity=validity(n), lifecycle=lifecycle(n), relationships=relations, linked=list(linked.values()), revisions_total=revisions)
    return result


_SIZES = {}
_measuring = threading.Lock()


def folder_sizes(paths):
    """Last measured folder sizes. Walking node_modules and .venv takes seconds, so it happens beside the request."""
    due = [p for p in paths if time.monotonic() - _SIZES.get(str(p), (float('-inf'), 0))[0] > 600]
    if due and _measuring.acquire(blocking=False):
        def measure():
            try:
                for path in due:
                    total = 0
                    for base, _, files in os.walk(path):
                        for name in files:
                            try:
                                total += os.path.getsize(os.path.join(base, name))
                            except OSError:
                                pass
                    _SIZES[str(path)] = (time.monotonic(), total)
            finally:
                _measuring.release()
            STORE.changed('sizes')  # an open page fetches the finished figures
        threading.Thread(target=measure, name='folder-sizes', daemon=True).start()
    return {str(p): _SIZES[str(p)][1] if str(p) in _SIZES else None for p in paths}


@router.get('/storage')
def storage_answer():
    return answer(STORE, 'storage', ('sizes', 'conversations', 'notes', 'events', 'catalog'), storage)


def storage():
    base = STORE.base
    root = base.parent
    databases = []
    for name, label, purpose in (
            ('gabios.sqlite', 'Hafıza ve konuşmalar', 'Kayıtlar, oturum başına güncel konuşma, arama dizini'),
            ('files.sqlite', 'Dosya kataloğu ve arama', 'Köklerdeki dosyaların listesi ve içlerinde geçen kelimeler; metin dosyanın kendisinden okunur'),
            ('calendar.sqlite', 'Takvim dizini', 'Tarihli mesajlar, gün bazında')):
        path = base / name
        if not path.exists():
            continue
        wal = Path(str(path) + '-wal')
        info = {'name': name, 'label': label, 'purpose': purpose, 'bytes': path.stat().st_size, 'wal_bytes': wal.stat().st_size if wal.exists() else 0}
        try:
            with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=5)) as db:
                page = db.execute('pragma page_size').fetchone()[0]
                info['free_bytes'] = db.execute('pragma freelist_count').fetchone()[0] * page
        except sqlite3.Error:
            info['free_bytes'] = None
        databases.append(info)
    places = [(path, label) for path, label in (
        (base / 'day-art', 'Günlük çizimlerin filmleri'), (base / 'vault-revisions', 'Markdown sürümleri'), (base / 'day-covers', 'Gün kapakları'),
        (STORE.archive, 'Konuşmaların veritabanı dışındaki kopyaları'),
        (root / 'backups', 'Yedekler'), (root / 'dist', 'Arayüz derlemesi'),
        (root / 'node_modules', 'Derleme bağımlılıkları'), (root / '.venv', 'Python ortamı')) if path.exists()]
    # Whatever else was put into the data folder takes up space, too.
    places += [(path, 'Elle alınan yedek' if path.name.startswith('yedek') else 'Diğer') for path in sorted(base.iterdir()) if path.is_dir() and path not in dict(places)]
    sizes = folder_sizes([path for path, _ in places])
    folders = [{'path': str(path), 'label': label, 'bytes': sizes[str(path)] or 0, 'measuring': sizes[str(path)] is None, 'temporary': path.name.startswith('yedek'),
                'files': len(list(path.glob('*.md.gz'))) if path.name == 'vault-revisions' else None} for path, label in places]
    legacy = [{'name': p.name, 'bytes': p.stat().st_size} for p in base.glob('gabios.legacy-*.sqlite')]
    db = STORE.reader()
    counts = {key: db.execute(f'select count(*) from {table}').fetchone()[0] for key, table in (
        ('conversations', 'conversations'), ('aliases', 'conversation_aliases'), ('history_rows', 'history_docsize'),
        ('notes', 'notes'), ('events', 'events'))}
    counts['copies'] = len(os.listdir(STORE.archive))
    return {'databases': databases, 'folders': folders, 'legacy': legacy, 'counts': counts,
            'total_bytes': sum(d['bytes'] + d['wal_bytes'] for d in databases) + sum(f['bytes'] for f in folders) + sum(l['bytes'] for l in legacy),
            'last_maintenance': STORE._last_maintenance and 'bu oturumda yapıldı', 'measured_at': datetime.now(timezone.utc).isoformat()}


@router.post('/maintenance')
def maintenance():
    return STORE.maintenance()


@router.get('/sources')
def sources_answer(status: str = '', limit: int = Query(100, ge=1, le=500)):
    return answer(STORE, ('sources', status, limit), ('source_files',), lambda: sources(status, limit))


def sources(status='', limit=100):
    db = STORE.reader()
    counts = {r[0]: r[1] for r in db.execute('select status,count(*) from source_files group by status')}
    items = [dict(r) for r in db.execute("""select path,status,error,conversations,updated from source_files where (?='' or status=?)
        order by case status when 'error' then 0 else 1 end,updated desc limit ?""", (status, status, limit))]
    return {'counts': counts, 'items': items, 'roots': STORE.status.get('roots', [])}


@router.get('/triage')
def triage_answer(limit: int = Query(60, ge=1, le=300)):
    return answer(STORE, ('triage', limit), ('notes',), lambda: triage_summary(limit))


def triage_summary(limit=60):
    notes = [n for n in STORE.records() if (n.get('triage') or {}).get('verdict')]
    counts = {}
    for n in notes:
        verdict = n['triage']['verdict'] if not n['triage'].get('undone_at') else 'undone'
        counts[verdict] = counts.get(verdict, 0) + 1
    recent = sorted(notes, key=lambda n: n['triage'].get('at') or '', reverse=True)
    items = [{**lean(n), 'triage': n['triage']} for n in recent if n['triage']['verdict'] in ('approve', 'dismiss', 'merged') and not n['triage'].get('undone_at')][:limit]
    return {'counts': counts, 'items': items, 'version': triage.VERSION}


@router.post('/triage/run')
def triage_run():
    return triage.run(STORE)


@router.post('/records/{identifier}/triage-undo')
def triage_undo(identifier: str, data: dict = Body(...)):
    if not isinstance(data.get('expectedRevision'), int):
        raise HTTPException(422, 'expectedRevision gerekli')
    try:
        return lean(triage.undo(STORE, identifier, data['expectedRevision']))
    except KeyError:
        raise HTTPException(404, 'Kayıt bulunamadı')
    except Conflict as error:
        raise HTTPException(409, str(error))
    except ValueError as error:
        raise HTTPException(422, str(error))


def _moment(value):
    stamp = source_time(value)
    return None if stamp == float('-inf') else stamp


@router.get('/claude')
def claude_status():
    from . import claude_client
    return fresh(STORE, ('drawing', 'steward'), claude_client.status)


@router.post('/claude/key')
def claude_key(data: dict = Body(...)):
    """Store the user's own API key in data/ (never in the vault, never echoed back)."""
    from . import claude_client
    key = str(data.get('key') or '').strip()
    if not key:
        claude_client.KEY_FILE.unlink(missing_ok=True)
        STORE.changed('drawing')
        return claude_client.status()
    if not key.startswith('sk-ant-') or len(key) < 40 or any(c.isspace() for c in key):
        raise HTTPException(422, 'Bu bir Anthropic API anahtarına benzemiyor (sk-ant- ile başlamalı).')
    claude_client.KEY_FILE.write_text(key, encoding='utf-8')
    claude_client.STATE['key_resting_until'] = 0
    STORE.changed('drawing')
    return claude_client.status()


def _local_day(value):
    stamp = source_time(value)
    return '' if stamp == float('-inf') else datetime.fromtimestamp(stamp, tz=ISTANBUL).date().isoformat()


@router.get('/month')
def month_answer(month: str):
    if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', month):
        raise HTTPException(400, 'Ay YYYY-AA olmalı.')
    return answer(STORE, ('month', month), ('calendar', 'conversations', 'notes', 'day_art', 'films'), lambda: month_overview(month))


def month_overview(month):
    """Everything the calendar draws for one month, in one response."""
    from . import art_film
    days = month_activity(month)
    art = {}
    for r in STORE.reader().execute("SELECT day,status,revision,title,caption,plan,svg<>'' AS has,instr(svg,'<animate')>0 AS animated FROM day_art WHERE day BETWEEN ? AND ?", (month + '-01', month + '-31')):
        plan = json.loads(r['plan']) if r['plan'] else {}
        art[r['day']] = {'status': r['status'], 'title': r['title'], 'caption': r['caption'], 'mood': plan.get('mood'), 'palette': plan.get('palette', []),
                         'url': f"/api/day-art/{r['day']}.svg?v={r['revision']}" if r['has'] else None, 'animated': bool(r['animated']),
                         **art_film.addresses(r['day'], r['revision'])}
    totals = {'messages': 0, 'active_days': 0, 'records': 0, 'tasks_done': 0, 'drawn': sum(1 for a in art.values() if a['url'])}
    projects, agents = {}, {}
    for item in days.values():
        if item['messages'] or item['journal'] or item['records'] or item['tasks_done']:
            totals['active_days'] += 1
        totals['messages'] += item['messages']
        totals['records'] += item['records']
        totals['tasks_done'] += item['tasks_done']
        for name, count in item['projects'].items():
            projects[name] = projects.get(name, 0) + count
        for name, count in item['agents'].items():
            agents[name] = agents.get(name, 0) + count
    return {'month': month, 'days': days, 'art': art, 'totals': totals,
            'projects': sorted(projects.items(), key=lambda x: -x[1])[:5], 'agents': sorted(agents.items(), key=lambda x: -x[1])}


def note_days():
    """What the records add to a day: journal, mood, new decisions, finished tasks."""
    def build():
        days = {}
        for n in STORE.records():
            kind, props = n.get('entity_type'), n.get('properties') or {}
            if kind == 'journal' and props.get('day'):
                entry = days.setdefault(str(props['day']), {})
                entry['journal'] = bool(n.get('body'))
                entry['mood'] = props.get('mood') or entry.get('mood', '')
            elif kind == 'task' and props.get('status') == 'done':
                entry = days.setdefault(_local_day(n.get('updatedAt')), {})
                entry['tasks_done'] = entry.get('tasks_done', 0) + 1
            elif not kind and n.get('status') == 'Geçerli' and lifecycle(n) == 'current':
                entry = days.setdefault(_local_day(n.get('createdAt') or n.get('date')), {})
                entry['records'] = entry.get('records', 0) + 1
        return days
    return remember(STORE, 'note-days', ('notes',), build)


def month_activity(month):
    """day -> messages, agents, projects, sessions, records, finished tasks, mood, journal."""
    days = {}

    def day(key):
        return days.setdefault(key, {'messages': 0, 'agents': {}, 'projects': {}, 'sessions': 0, 'records': 0, 'tasks_done': 0, 'mood': '', 'journal': False})

    known = sessions_by_id(STORE)
    for r in day_sessions(STORE, month + '-01', month + '-31'):
        item, count = day(r['day']), r['messages']
        item['messages'] += count
        item['sessions'] += 1
        item['agents'][r['agent']] = item['agents'].get(r['agent'], 0) + count
        project = (known.get((r['agent'], r['session_id'])) or {}).get('project')
        if project:
            item['projects'][project] = item['projects'].get(project, 0) + count
    for key, entry in note_days().items():
        if key.startswith(month):
            day(key).update(entry)
    for item in days.values():
        item['top_project'] = max(item['projects'], key=item['projects'].get) if item['projects'] else ''
    return days


@router.get('/year')
def year_answer(year: int):
    return answer(STORE, ('year', year), ('calendar', 'day_art'), lambda: year_overview(year))


def year_overview(year):
    months = {f'{year}-{m:02d}': {'messages': 0, 'active_days': 0, 'drawn': 0} for m in range(1, 13)}
    for day, count in message_days(STORE).items():
        if day[:7] in months:
            months[day[:7]]['messages'] += count
            months[day[:7]]['active_days'] += 1
    try:
        for key, count in STORE.reader().execute("SELECT substr(day,1,7),COUNT(*) FROM day_art WHERE svg<>'' AND day BETWEEN ? AND ? GROUP BY 1", (f'{year}-01-01', f'{year}-12-31')):
            if key in months:
                months[key]['drawn'] = count
    except sqlite3.OperationalError:
        pass
    return {'year': year, 'months': months}

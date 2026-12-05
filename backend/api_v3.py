"""Lean read models for the interface. Bodies and evidence are loaded per record, never in bulk."""
import json
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Body
from .core import validity, Conflict
from . import triage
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


def memory_notes():
    return [n for n in STORE.summary_notes(reader=True) if not n.get('entity_type')]


@router.get('/overview')
def overview():
    db = STORE.reader()
    notes = STORE.summary_notes(reader=True)
    if True:
        records = [n for n in notes if not n.get('entity_type') and lifecycle(n) == 'current']
        tasks = [n for n in notes if n.get('entity_type') == 'task' and not n.get('archived')]
        projects = [n for n in notes if n.get('entity_type') == 'project' and not n.get('archived')]
        agents = [dict(r) for r in db.execute('select agent,count(*) conversations,max(updated) last_capture from conversations group by agent order by conversations desc')]
        contradictions = db.execute("select count(*) from relationships where type='contradicts'").fetchone()[0]
        conversations = db.execute('select count(*) from conversations').fetchone()[0]
    status = {k: STORE.status.get(k) for k in ('phase', 'running', 'sources_total', 'sources_done', 'errors', 'last_scan', 'watching')}
    task_status = lambda t: t.get('properties', {}).get('status')
    return {
        'revision': STORE.revision, 'status': status, 'agents': agents,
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
def records(q: str = '', status: str = '', kind: str = '', project: str = '', agent: str = '',
            lifecycle_filter: str = Query('current', alias='lifecycle'), pinned: bool = False,
            sort: str = 'updated', offset: int = 0, limit: int = Query(50, ge=1, le=1000)):
    if sort not in SORTS:
        raise HTTPException(422, 'Desteklenmeyen sıralama.')
    words = [w for w in re.findall(r'\w+', q.casefold()) if len(w) > 1]
    notes = memory_notes()
    items, facets = [], {'kind': {}, 'project': {}, 'status': {}, 'lifecycle': {}}
    for n in notes:
        row = lean(n)
        if lifecycle_filter != 'all' and row['lifecycle'] != lifecycle_filter:
            facets['lifecycle'][row['lifecycle']] = facets['lifecycle'].get(row['lifecycle'], 0) + 1
            continue
        facets['lifecycle'][row['lifecycle']] = facets['lifecycle'].get(row['lifecycle'], 0) + 1
        if words:
            hay = ' '.join([n.get('title', ''), n.get('body', ''), n.get('project', ''), ' '.join(n.get('tags', []))]).casefold()
            if not all(w in hay for w in words):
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
def record(identifier: str, sources: int = Query(40, ge=0, le=500)):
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


def size(path):
    path = Path(path)
    if path.is_file():
        return path.stat().st_size
    # Folder walks (node_modules, .venv) are slow; a ten-minute old figure is fine here.
    import time as _time
    cached = _SIZES.get(str(path))
    if cached and _time.monotonic() - cached[0] < 600:
        return cached[1]
    total = 0
    for base, _, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(base, name))
            except OSError:
                pass
    _SIZES[str(path)] = (_time.monotonic(), total)
    return total


@router.get('/storage')
def storage():
    base = STORE.base
    root = base.parent
    databases = []
    for name, label, purpose in (
            ('gabios.sqlite', 'Hafıza ve konuşmalar', 'Kayıtlar, oturum başına güncel konuşma, arama dizini'),
            ('file-catalog.sqlite', 'Dosya kataloğu', 'İzin verilen köklerdeki dosyalar ve metin parçaları'),
            ('unified-search.sqlite', 'Dosya arama dizini', 'Katalogdaki metnin tam metin dizini'),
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
    folders = []
    for path, label in ((base / 'vault-revisions', 'Markdown sürümleri'), (base / 'day-covers', 'Gün kapakları'),
                        (root / 'backups', 'Yedekler'), (root / 'dist', 'Arayüz derlemesi'),
                        (root / 'node_modules', 'Derleme bağımlılıkları'), (root / '.venv', 'Python ortamı')):
        if path.exists():
            folders.append({'path': str(path), 'label': label, 'bytes': size(path),
                            'files': len(list(path.glob('*.md.gz'))) if path.name == 'vault-revisions' else None})
    legacy = [{'name': p.name, 'bytes': p.stat().st_size} for p in base.glob('gabios.legacy-*.sqlite')]
    with STORE.lock:
        counts = {
            'conversations': STORE.db.execute('select count(*) from conversations').fetchone()[0],
            'aliases': STORE.db.execute('select count(*) from conversation_aliases').fetchone()[0],
            'history_rows': STORE.db.execute('select count(*) from history_search').fetchone()[0],
            'notes': STORE.db.execute('select count(*) from notes').fetchone()[0],
            'events': STORE.db.execute('select count(*) from events').fetchone()[0],
        }
    report = base / 'storage-compaction.json'
    return {'databases': databases, 'folders': folders, 'legacy': legacy, 'counts': counts,
            'total_bytes': sum(d['bytes'] + d['wal_bytes'] for d in databases) + sum(f['bytes'] for f in folders) + sum(l['bytes'] for l in legacy),
            'last_compaction': json.loads(report.read_text(encoding='utf-8')) if report.exists() else None,
            'last_maintenance': STORE._last_maintenance and 'bu oturumda yapıldı', 'measured_at': datetime.now(timezone.utc).isoformat()}


@router.post('/maintenance')
def maintenance():
    return STORE.maintenance()


@router.get('/sources')
def sources(status: str = '', limit: int = Query(100, ge=1, le=500)):
    with STORE.lock:
        counts = {r[0]: r[1] for r in STORE.db.execute('select status,count(*) from source_files group by status')}
        rows = [dict(r) for r in STORE.db.execute("""select path,status,error,conversations,updated from source_files where (?='' or status=?)
            order by case status when 'error' then 0 else 1 end,updated desc limit ?""", (status, status, limit))]
    return {'counts': counts, 'items': rows, 'roots': STORE.status.get('roots', []), 'status': {k: STORE.status.get(k) for k in ('phase', 'running', 'sources_total', 'sources_done', 'last_scan', 'last_changes', 'watching', 'errors')}}


@router.get('/triage')
def triage_summary(limit: int = Query(60, ge=1, le=300)):
    notes = [n for n in STORE.summary_notes(reader=True) if (n.get('triage') or {}).get('verdict')]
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
    from .workspace import source_time
    stamp = source_time(value)
    return None if stamp == float('-inf') else stamp


@router.get('/projects')
def project_stats():
    """Activity per project derived from conversations, records and tasks."""
    rows = STORE.reader().execute('select c.project,c.agent,c.created,m.last_at from conversations c left join conversation_metadata m on m.hash=c.hash').fetchall()
    notes = STORE.summary_notes(reader=True)
    stats = {}
    for row in rows:
        name = row['project'] or ''
        if not name:
            continue
        item = stats.setdefault(name, {'conversations': 0, 'agents': {}, 'last_activity': None})
        item['conversations'] += 1
        item['agents'][row['agent']] = item['agents'].get(row['agent'], 0) + 1
        moment = _moment(row['last_at']) or _moment(row['created'])
        if moment and (item['last_activity'] is None or moment > item['last_activity']):
            item['last_activity'] = moment
    for n in notes:
        if n.get('entity_type') or lifecycle(n) != 'current':
            continue
        item = stats.setdefault(n.get('project', ''), {'conversations': 0, 'agents': {}, 'last_activity': None})
        item['records'] = item.get('records', 0) + 1
        item['valid'] = item.get('valid', 0) + (n.get('status') == 'Geçerli')
    try:
        folder_rows = STORE.reader().execute('SELECT name,path,group_name,last_activity,files,missing FROM project_folders').fetchall()
    except Exception:  # noqa: BLE001 - table appears after the first workspace scan
        folder_rows = []
    for row in folder_rows:
        item = stats.setdefault(row['name'], {'conversations': 0, 'agents': {}, 'last_activity': None})
        item.update(folder=row['path'], group=row['group_name'], files=row['files'], folder_missing=bool(row['missing']))
        moment = _moment(row['last_activity'])
        item['folder_activity'] = row['last_activity']
        if moment and (item['last_activity'] is None or moment > item['last_activity']):
            item['last_activity'] = moment
    result = {}
    for name, item in stats.items():
        last = item['last_activity']
        result[name] = {**item, 'last_activity': datetime.fromtimestamp(last, tz=timezone.utc).isoformat() if last else None,
                        'records': item.get('records', 0), 'valid': item.get('valid', 0),
                        'top_agent': max(item['agents'], key=item['agents'].get) if item['agents'] else None}
    return {'projects': result}


@router.get('/claude')
def claude_status():
    from . import claude_client
    return claude_client.status()


@router.post('/claude/key')
def claude_key(data: dict = Body(...)):
    """Store the user's own API key in data/ (never in the vault, never echoed back)."""
    from . import claude_client
    key = str(data.get('key') or '').strip()
    if not key:
        claude_client.KEY_FILE.unlink(missing_ok=True)
        return claude_client.status()
    if not key.startswith('sk-ant-') or len(key) < 40 or any(c.isspace() for c in key):
        raise HTTPException(422, 'Bu bir Anthropic API anahtarına benzemiyor (sk-ant- ile başlamalı).')
    claude_client.KEY_FILE.write_text(key, encoding='utf-8')
    claude_client.STATE['key_resting_until'] = 0
    return claude_client.status()


def _calendar_db():
    path = STORE.base / 'calendar.sqlite'
    return sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=10) if path.exists() else None


def _local_day(value):
    from .workspace import source_time
    from zoneinfo import ZoneInfo
    stamp = source_time(value)
    if stamp == float('-inf'):
        return ''
    return datetime.fromtimestamp(stamp, tz=ZoneInfo('Europe/Istanbul')).date().isoformat()


_month_cache = {}


@router.get('/month')
def month_overview(month: str):
    """Everything the calendar draws for one month, in one response."""
    if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', month):
        raise HTTPException(400, 'Ay YYYY-AA olmalı.')
    from .day_art import activity_signature
    key = activity_signature()
    cached = _month_cache.get(month)
    if not cached or cached[0] != key:
        cached = (key, _month_activity(month))
        _month_cache[month] = cached
        while len(_month_cache) > 24:
            _month_cache.pop(next(iter(_month_cache)))
    days = json.loads(cached[1])
    # Drawings change on their own clock, so they are always read fresh (one small indexed query).
    art = {}
    for r in STORE.reader().execute("SELECT day,status,revision,title,caption,plan,svg<>'' AS has FROM day_art WHERE day BETWEEN ? AND ?", (month + '-01', month + '-31')):
        plan = json.loads(r['plan']) if r['plan'] else {}
        art[r['day']] = {'status': r['status'], 'title': r['title'], 'caption': r['caption'], 'mood': plan.get('mood'), 'palette': plan.get('palette', []),
                         'url': f"/api/day-art/{r['day']}.svg?v={r['revision']}" if r['has'] else None}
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


def _month_activity(month):
    """Per-day activity for a month, serialized; recomputed only when the archive or calendar changes."""
    days = {}

    def day(key):
        return days.setdefault(key, {'messages': 0, 'agents': {}, 'projects': {}, 'sessions': 0, 'records': 0, 'tasks_done': 0, 'mood': '', 'journal': False})

    db = STORE.reader()
    groups = []
    cal = _calendar_db()
    if cal:
        with closing(cal):
            groups = cal.execute('SELECT day,agent,session_id,COUNT(*) FROM messages WHERE day BETWEEN ? AND ? GROUP BY day,agent,session_id', (month + '-01', month + '-31')).fetchall()
    # Only this month's sessions are looked up, not the whole archive.
    session_project = {}
    sessions = sorted({session for _, _, session, _ in groups if session})
    for start in range(0, len(sessions), 500):
        chunk = sessions[start:start + 500]
        for r in db.execute(f"select agent,session_id,project from conversations where session_id in ({','.join('?' * len(chunk))})", chunk):
            session_project[(r['agent'], r['session_id'])] = r['project'] or ''
    for key, agent, session, count in groups:
        item = day(key)
        item['messages'] += count
        item['sessions'] += 1
        item['agents'][agent] = item['agents'].get(agent, 0) + count
        project = session_project.get((agent, session))
        if project:
            item['projects'][project] = item['projects'].get(project, 0) + count
    for n in STORE.summary_notes(reader=True):
        kind = n.get('entity_type')
        props = n.get('properties') or {}
        if kind == 'journal' and str(props.get('day', '')).startswith(month):
            item = day(props['day'])
            item['journal'] = bool(n.get('body'))
            item['mood'] = props.get('mood') or item['mood']
        elif kind == 'task' and props.get('status') == 'done':
            key = _local_day(n.get('updatedAt'))
            if key.startswith(month):
                day(key)['tasks_done'] += 1
        elif not kind and n.get('status') == 'Geçerli' and lifecycle(n) == 'current':
            key = _local_day(n.get('createdAt') or n.get('date'))
            if key.startswith(month):
                day(key)['records'] += 1
    for item in days.values():
        item['top_project'] = max(item['projects'], key=item['projects'].get) if item['projects'] else ''
    return json.dumps(days, ensure_ascii=False)


@router.get('/year')
def year_overview(year: int):
    months = {f'{year}-{m:02d}': {'messages': 0, 'active_days': 0, 'drawn': 0} for m in range(1, 13)}
    cal = _calendar_db()
    if cal:
        with closing(cal):
            for key, count, active in cal.execute("SELECT substr(day,1,7),COUNT(*),COUNT(DISTINCT day) FROM messages WHERE day BETWEEN ? AND ? GROUP BY 1", (f'{year}-01-01', f'{year}-12-31')):
                if key in months:
                    months[key].update(messages=count, active_days=active)
    try:
        for key, count in STORE.reader().execute("SELECT substr(day,1,7),COUNT(*) FROM day_art WHERE svg<>'' AND day BETWEEN ? AND ? GROUP BY 1", (f'{year}-01-01', f'{year}-12-31')):
            if key in months:
                months[key]['drawn'] = count
    except sqlite3.OperationalError:
        pass
    return {'year': year, 'months': months}

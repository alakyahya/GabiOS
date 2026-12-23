"""Durable workspace entities backed by the same revisioned Markdown note store.

Entity status is a working state, never a claim that historical text is valid
memory. No separate mutable copy of title/body is maintained.
"""
import copy
import json
import math
import re
import uuid
from datetime import date

from fastapi import APIRouter, Body, HTTPException, Query
from . import links, projects
from .core import Conflict, _copy, now
from .readcache import answer, fresh
from .paths import owner_name

router = APIRouter(prefix='/api/v2')
STORE = None
COLLECTIONS = {'projects': 'project', 'tasks': 'task', 'people': 'person', 'journal': 'journal', 'views': 'view'}
KINDS = {'project': 'Proje', 'task': 'Görev', 'person': 'Kişi', 'journal': 'Günlük', 'view': 'Görünüm'}
DEFAULTS = {
    'project': {'purpose': '', 'state': 'unknown', 'next_step': '', 'blocker': '', 'aliases': [], 'origin': 'manual'},
    'task': {'project_id': '', 'status': 'todo', 'priority': 'normal', 'due_date': '', 'blocker': '', 'note_ids': [], 'sort_order': 0},
    'person': {'aliases': [], 'relationship': '', 'contact': '', 'note_ids': []},
    'journal': {'day': '', 'mood': '', 'highlights': [], 'note_ids': []},
    'view': {'route': 'memory', 'layout': 'list', 'filters': {}, 'sort': 'updated_desc', 'columns': []},
}
STRINGS = {'purpose': 4000, 'next_step': 4000, 'blocker': 4000, 'project_id': 100,
           'relationship': 2000, 'contact': 2000, 'mood': 300, 'sort': 100}
ENUMS = {'state': {'unknown', 'planned', 'active', 'paused', 'completed'},
         'status': {'todo', 'doing', 'blocked', 'done'}, 'priority': {'low', 'normal', 'high'},
         'layout': {'list', 'table', 'cards', 'calendar', 'board'},
         'route': {'home', 'today', 'memory', 'timeline', 'calendar', 'projects', 'people', 'journal', 'tasks', 'review', 'atlas', 'messages', 'sources', 'agents', 'insights'}}


def setup(store):
    global STORE
    STORE = store


def _fail(message):
    raise HTTPException(422, message)


def _text(value, key, maximum, empty=True):
    if not isinstance(value, str) or len(value) > maximum or '\x00' in value:
        _fail(f'{key}: geçerli, en fazla {maximum} karakterlik metin gerekli.')
    if not empty and not value.strip():
        _fail(f'{key}: boş olamaz.')
    return value


def _day(value, key, optional=False):
    if optional and value == '':
        return ''
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        _fail(f'{key}: YYYY-MM-DD gerekli.')
    try:
        date.fromisoformat(value)
    except ValueError:
        _fail(f'{key}: geçersiz takvim günü.')
    return value


def flatten(note):
    result = {k: note.get(k) for k in ('id', 'title', 'body', 'project', 'revision', 'entity_type', 'createdAt', 'updatedAt', 'archived')}
    result['archived'] = bool(result['archived'])
    result['createdAt'] = result['createdAt'] or note.get('date') or note.get('updatedAt')
    result['properties'] = _copy(note.get('properties', {}))
    result.update(result['properties'])
    return result


def entities(store, kind=None, include_archived=False):
    return [flatten(n) for n in store.records() if n.get('entity_type') in KINDS
            and (kind is None or n['entity_type'] == kind) and (include_archived or not n.get('archived'))]


def _get(store, kind, identifier):
    try:
        note = store.note(identifier)
    except KeyError:
        raise HTTPException(404, 'Kayıt bulunamadı.')
    if note.get('entity_type') != kind:
        raise HTTPException(404, 'Bu koleksiyonda kayıt bulunamadı.')
    return note


def validate_properties(store, kind, properties, creating=False):
    if not isinstance(properties, dict):
        _fail('properties nesne olmalı.')
    unknown = set(properties) - set(DEFAULTS[kind])
    if unknown:
        _fail('Bilinmeyen özellik: ' + ', '.join(sorted(unknown)))
    result = copy.deepcopy(DEFAULTS[kind]) if creating else {}
    for key, value in properties.items():
        if key in STRINGS:
            result[key] = _text(value, key, STRINGS[key])
        elif key in ENUMS:
            if not isinstance(value, str) or value not in ENUMS[key]:
                _fail(f'{key}: desteklenmeyen değer.')
            result[key] = value
        elif key in ('day', 'due_date'):
            result[key] = _day(value, key, key == 'due_date')
        elif key in ('aliases', 'highlights', 'note_ids', 'columns'):
            if not isinstance(value, list) or len(value) > 200:
                _fail(f'{key}: en fazla 200 öğelik liste gerekli.')
            maximum = 2000 if key == 'highlights' else 180
            result[key] = [_text(v, key, maximum, False) for v in value]
            if key == 'note_ids':
                for identifier in result[key]:
                    try:
                        store.note(identifier)
                    except KeyError:
                        _fail(f'Bağlı kayıt bulunamadı: {identifier}')
        elif key == 'sort_order':
            if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value) or abs(value) > 1e9:
                _fail('sort_order: sonlu sayı gerekli.')
            result[key] = value
        elif key == 'filters':
            if not isinstance(value, dict) or len(json.dumps(value, ensure_ascii=False)) > 10000:
                _fail('filters: en fazla 10000 karakterlik nesne gerekli.')
            allowed = {'query', 'project', 'status', 'kind', 'tag', 'agent', 'favorites', 'personal', 'archived', 'day', 'project_id', 'priority', 'lifecycle'}
            if set(value) - allowed:
                _fail('filters: desteklenmeyen filtre alanı.')
            if any(not isinstance(v, (str, bool, int)) for v in value.values()):
                _fail('filters: yalnız metin, boolean veya sayı değerleri kabul edilir.')
            result[key] = copy.deepcopy(value)
        elif key == 'origin':
            if value not in ('manual', 'conversations'):
                _fail('origin: geçersiz kayıt kökeni.')
            result[key] = value
    if kind == 'journal' and creating and not result['day']:
        _fail('Günlük kaydı için day gerekli.')
    if kind == 'task' and result.get('project_id'):
        try:
            linked = _get(store, 'project', result['project_id'])
        except HTTPException:
            _fail('Bağlı proje bulunamadı.')
        if linked.get('archived'):
            _fail('Arşivlenmiş projeye yeni görev bağlanamaz.')
    return result


def mutate(store, kind, payload, identifier=None):
    if not isinstance(payload, dict):
        _fail('JSON nesne gerekli.')
    if len(json.dumps(payload, ensure_ascii=False)) > 150000:
        _fail('Kayıt boyutu çok büyük.')
    allowed = {'title', 'name', 'body', 'project', 'properties', 'expectedRevision', 'archived', *DEFAULTS[kind]}
    if set(payload) - allowed:
        _fail('Bilinmeyen kayıt alanı: ' + ', '.join(sorted(set(payload) - allowed)))
    with store.lock:
        store.import_vault()
        old = _get(store, kind, identifier) if identifier else None
        expected = payload.get('expectedRevision')
        if old and (isinstance(expected, bool) or not isinstance(expected, int) or expected < 1):
            _fail('Düzenleme için expectedRevision gerekli.')
        if old and old.get('revision', 1) != expected:
            raise HTTPException(409, 'Kayıt değişti. Yeni sürümü okuyup tekrar düzenleyin.')
        if 'archived' in payload and not isinstance(payload['archived'], bool):
            _fail('archived boolean olmalı.')
        title = _text(payload.get('title', payload.get('name', (old or {}).get('title', ''))), 'title', 180, False).strip()
        if kind == 'project':
            duplicate = next((n for n in entities(store, 'project', True) if n['id'] != identifier and n['title'].casefold() == title.casefold()), None)
            if duplicate and not old and duplicate.get('dismissed'):  # it was no project so far, and now the person says it is
                return mutate(store, kind, {**payload, 'archived': False, 'expectedRevision': duplicate['revision']}, duplicate['id'])
            if duplicate:
                raise HTTPException(409, 'Bu isimde bir proje zaten var; mevcut kaydı açın veya arşivden geri getirin.')
            if old and old.get('properties', {}).get('dismissed') and payload.get('archived') is False:
                projects.bring_back(old)
                old = _get(store, kind, identifier)
                expected = old['revision']
        body = _text(payload.get('body', (old or {}).get('body', '')), 'body', 100000)
        provided = copy.deepcopy(payload.get('properties', {}))
        if not isinstance(provided, dict):
            _fail('properties nesne olmalı.')
        for key in DEFAULTS[kind]:
            if key in payload:
                if key in provided and provided[key] != payload[key]:
                    _fail(f'{key}: alan ve properties değerleri çelişiyor.')
                provided[key] = payload[key]
        props = {**((old or {}).get('properties', {})), **validate_properties(store, kind, provided, creating=old is None)}
        project = _text(payload.get('project', (old or {}).get('project', 'Kişisel')), 'project', 120, False)
        if kind == 'project':
            project = title
            props = projects.by_person(old, title, props)
        elif kind == 'task' and props.get('project_id'):
            project = _get(store, 'project', props['project_id'])['title']
        timestamp = now()
        action = 'restored' if old and old.get('archived') and payload.get('archived') is False else 'archived' if payload.get('archived') else 'updated' if old else 'created'
        previous = {'title': old['title'], 'body': old['body'], 'properties': copy.deepcopy(old.get('properties', {})), 'archived': bool(old.get('archived')), 'project': old['project']} if old else None
        n = {**(old or {}), 'id': identifier or ('WS-' + kind.upper() + '-' + uuid.uuid4().hex[:12]),
             'title': title, 'body': body, 'project': project, 'scope': project, 'kind': KINDS[kind],
             'status': 'Taslak', 'entity_type': kind, 'properties': props, 'archived': payload.get('archived', bool((old or {}).get('archived'))),
             'createdAt': (old or {}).get('createdAt', timestamp), 'updatedAt': timestamp,
             'source': (old or {}).get('source', 'GabiOS · kullanıcı çalışma kaydı'),
             'author': (old or {}).get('author', owner_name() or 'Kullanıcı'),
             'history': [{'text': 'Çalışma kaydı ' + action, 'time': timestamp, 'actor': 'user', 'previous': previous}, *(old or {}).get('history', [])]}
        try:
            saved = store.put_note(n, expected=expected, actor='user')
        except Conflict as exc:
            raise HTTPException(409, str(exc))
        store.event('workspace_' + action, {'id': saved['id'], 'entity_type': kind, 'title': saved['title'], 'revision': saved['revision'], 'project': project})
        if kind == 'project' and projects.leads_elsewhere(previous, saved):
            links.settle(store)
        return flatten(saved)


def thin_note(note):
    return {k: note.get(k) for k in ('id', 'title', 'body', 'project', 'kind', 'status', 'revision', 'updatedAt', 'date', 'relatedIds', 'tags', 'entity_type')}


def event_row(row):
    return {**dict(row), 'details': json.loads(row['details'])}


# A Markdown edit reaches these answers through the memory worker, which looks at the files every two seconds.
@router.get('/workspace')
def workspace_answer(include_archived: bool = False):
    return answer(STORE, ('workspace', include_archived), ('notes', 'workspace_events'), lambda: workspace(include_archived))


def workspace(include_archived=False):
    result = {collection: entities(STORE, kind, include_archived) for collection, kind in COLLECTIONS.items()}
    result['counts'] = {collection: len(items) for collection, items in result.items()}
    result['counts']['completed_tasks'] = sum(t.get('status') == 'done' and not t.get('archived') for t in result['tasks'])
    result['counts']['blocked_tasks'] = sum(t.get('status') == 'blocked' and not t.get('archived') for t in result['tasks'])
    result['events'] = [event_row(r) for r in STORE.reader().execute("select id,at,type,details from events where type like 'workspace_%' order by id desc limit 80")]
    return result


@router.get('/projects/{identifier}')
def project_answer(identifier: str):
    return answer(STORE, ('project', identifier), ('notes', 'conversations', 'workspace_events', 'projects'), lambda: project_detail(identifier))


def project_detail(identifier):
    project = _get(STORE, 'project', identifier)
    names = list(dict.fromkeys([project['title'], *project.get('properties', {}).get('aliases', [])]))  # what happened long ago is logged under the name of that time
    tasks = [t for t in entities(STORE, 'task') if t.get('project_id') == identifier]
    notes = [thin_note(n) for n in STORE.records(archived=False) if not n.get('entity_type') and n.get('project') == project['title'] and not n.get('archived')]
    db = STORE.reader()
    sessions = [r for r in STORE.sessions() if r['project'] == project['title']]
    placeholders = ','.join('?' for _ in names)
    mine = f"from events where type like 'workspace_%' and json_extract(details,'$.project') in ({placeholders})"
    events = [event_row(r) for r in db.execute(f'select id,at,type,details {mine} order by id desc limit 100', names)]
    return {'project': flatten(project), 'tasks': tasks, 'notes': notes, 'events': events,
            'conversation_count': len(sessions), 'last_conversation': max(sessions, key=lambda r: r['last_at'], default=None),
            'event_count': db.execute(f'select count(*) {mine}', names).fetchone()[0], 'folders': links.folders(STORE).get(project['title'], [])[:4]}


@router.get('/activity-log')
def activity_log(limit: int = Query(40, ge=1, le=200)):
    db = STORE.reader()
    usage = [dict(r) for r in db.execute('select at,agent,query,project,budget,returned_tokens,note_ids from usage order by id desc limit ?', (limit,))]
    for row in usage:
        try:
            row['note_ids'] = json.loads(row['note_ids'])
        except (TypeError, ValueError):
            pass
    events = [event_row(r) for r in db.execute('select id,at,type,details from events order by id desc limit ?', (limit,))]
    return {'usage': usage, 'events': events, 'date_meaning': 'observed_tool_activity', 'personal_connections': []}


@router.get('/archive')
def archive_answer():
    return answer(STORE, 'archived-entities', ('notes',), archive)


def archive():
    items = [item for item in entities(STORE, include_archived=True) if item.get('archived')]
    items.sort(key=lambda item: item.get('updatedAt') or '', reverse=True)
    return {'items': items, 'total': len(items)}


@router.get('/conversation-captures')
def conversation_captures(agent: str, session_id: str):
    from .workspace import conversation_captures as get_captures
    return get_captures(agent, session_id)


def _collection(collection):
    if collection not in COLLECTIONS:
        raise HTTPException(404, 'Koleksiyon bulunamadı.')
    return COLLECTIONS[collection]


@router.get('/{collection}')
def list_answer(collection: str, include_archived: bool = False):
    kind = _collection(collection)
    return answer(STORE, ('entities', kind, include_archived), ('notes',), lambda: list_entities(kind, include_archived))


def list_entities(kind, include_archived=False):
    items = entities(STORE, kind, include_archived)
    items.sort(key=lambda n: n.get('updatedAt') or '', reverse=True)
    return {'items': items, 'total': len(items)}


@router.post('/{collection}', status_code=201)
def create_entity(collection: str, payload: dict = Body(...)):
    return mutate(STORE, _collection(collection), payload)


@router.get('/{collection}/{identifier}')
def get_entity(collection: str, identifier: str):
    kind = _collection(collection)
    with STORE.lock:
        STORE.import_vault()  # an edit made in Obsidian a moment ago is part of the answer
        return fresh(STORE, ('notes',), lambda: flatten(_get(STORE, kind, identifier)))


@router.patch('/{collection}/{identifier}')
def patch_entity(collection: str, identifier: str, payload: dict = Body(...)):
    return mutate(STORE, _collection(collection), payload, identifier)


@router.delete('/{collection}/{identifier}')
def archive_entity(collection: str, identifier: str, expectedRevision: int = Query(..., ge=1)):
    return mutate(STORE, _collection(collection), {'archived': True, 'expectedRevision': expectedRevision}, identifier)

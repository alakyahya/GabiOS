"""Bounded, source-grounded daily recap. Never generates prose or mood."""
import json
import re
import sqlite3
import zlib
from collections import defaultdict
from functools import lru_cache
from datetime import date, datetime, time, timedelta, timezone

from fastapi import APIRouter, HTTPException
from .calendar_index import TZ, day_sessions, instant, moment, reader, sessions_by_id
from .sources import UNNAMED, automatic, codex_metadata, plain, source_origin
from .core import unpack_one
from .readcache import answer, remember

router = APIRouter()
STORE = None
LIMIT = 8
STOP = re.compile(r'(?:dur|stop|iptal|kapat)\b', re.I)


def setup(store):
    global STORE
    STORE = store
    quoted_turn.cache_clear()


def approved_sources():
    """(record, one of its sources, the conversation that holds it now) for everything the user approved."""
    def build():
        records = {n['id']: n for n in STORE.records()
                   if n.get('status') == 'Geçerli' and n.get('reviewed_by') == 'explicit_user_evidence' and not n.get('excluded_curation')}
        db = STORE.reader()
        pairs = [(records[r['id']], source) for r in db.execute(
            f"SELECT id,json_extract(data,'$.sources') sources FROM notes WHERE id IN ({','.join('?' * len(records))})", list(records))
            for source in json.loads(r['sources'] or '[]') if source.get('conversation')]
        hashes = list({source['conversation'] for _, source in pairs})
        moved = dict(db.execute(f"SELECT hash,target FROM conversation_aliases WHERE hash IN ({','.join('?' * len(hashes))})", hashes).fetchall())
        return [(record, source, moved.get(source['conversation'], source['conversation'])) for record, source in pairs]
    return remember(STORE, 'approved-sources', ('notes', 'conversations'), build)


@lru_cache(maxsize=4000)
def quoted_turn(sha, turn, quote):
    """(is the quote in that message, who wrote the message). A hash stands for one content, so the answer never changes."""
    row = STORE.reader().execute('SELECT messages FROM conversations WHERE hash=?', (sha,)).fetchone()
    message = unpack_one(row['messages'], turn) if row and isinstance(turn, int) else None
    if not message:
        return False, None
    return quote in message['text'], {'kind': 'agent_task'} if automatic(message) else message.get('source_origin')


def decision_days():
    """day -> decisions. They are dated by the human message that states them, never by record imports or updates."""
    def build():
        sessions = {r['hash']: r for r in STORE.sessions()}
        quotes = [(n, q, sha) for n, q, sha in approved_sources()
                  if sha in sessions and q.get('quote') and not (n.get('entity_type') or n.get('superseded_by') or n.get('archived'))]
        native = native_sessions({sessions[sha]['session_id'] for _, _, sha in quotes if sessions[sha]['agent'] == 'Codex'})
        db, found = reader(STORE), defaultdict(dict)
        for note, quote, sha in quotes if db else ():
            source, turn = sessions[sha], quote.get('turn')
            message = db.execute("""SELECT m.day,m.at FROM messages m JOIN sessions s ON s.id=m.session
                WHERE s.agent=? AND s.session_id=? AND m.turn=? AND m.role='user'""", (source['agent'], source['session_id'], turn)).fetchone()
            quoted, origin = quoted_turn(sha, turn, quote['quote']) if message else (False, None)
            if not quoted:
                continue
            origin = origin or quote.get('source_origin')
            if source['agent'] == 'Codex':
                origin = source_origin({'agent': 'Codex', 'session_id': source['session_id'], 'source_origin': origin}, {'source_origin': origin}, native)
            if (origin or {}).get('kind') not in (('human',) if source['agent'] == 'Codex' else ('human', 'user_role')):
                continue
            item = {'id': note['id'], 'title': plain(note['title']), 'project': note['project'],
                    'source': {'hash': sha, 'turn_idx': turn, 'session_id': source['session_id'], 'agent': source['agent'], 'at': moment(message['at'])}}
            earlier = found[message['day']].get(note['id'])
            if not earlier or item['source']['at'] < earlier['source']['at']:
                found[message['day']][note['id']] = item
        return {day: sorted(items.values(), key=lambda d: (d['source']['at'], d['id'])) for day, items in found.items()}
    return remember(STORE, 'decision-days', ('notes', 'conversations', 'calendar'), build)


def native_sessions(ids):
    """What Codex itself knows about these sessions."""
    ids = list(ids)
    try:
        return codex_metadata(ids) if ids else {}
    except (OSError, sqlite3.Error):
        return {}


def section(items):
    return {'items': items[:LIMIT], 'total': len(items), 'limit': LIMIT}


def task_item(note, revision=None, at=None):
    props = note.get('properties', {})
    return {'id': note['id'], 'title': plain(note.get('title') or ''), 'project': note.get('project', ''),
            'status': props.get('status'), 'due_date': props.get('due_date', ''),
            'blocker': str(props.get('blocker', ''))[:300],
            'source': {'note_id': note['id'], 'revision': revision or note.get('revision'), 'at': at}}


def task_sections(store, start, end):
    # Fetch only task revisions, not conversation bodies or unrelated records.
    current = {n['id']: n for n in store.records() if n.get('entity_type') == 'task'}
    histories = defaultdict(list)
    for row in store.reader().execute(f'''SELECT r.* FROM note_revisions r
            WHERE r.note_id IN ({','.join('?' * len(current))}) AND r.at<?
            AND (r.at>=? OR r.revision=(SELECT MAX(p.revision) FROM note_revisions p
                WHERE p.note_id=r.note_id AND p.at<?)
                OR r.revision=(SELECT MAX(p.revision) FROM note_revisions p
                WHERE p.note_id=r.note_id AND p.at<? AND p.actor IN ('user','Obsidian')))
            ORDER BY r.note_id,r.revision''',
            (*current, end.isoformat(), start.isoformat(), start.isoformat(), start.isoformat())):
        stamp = instant(row['at'])
        if stamp is None or stamp >= end:
            continue
        try:
            note = json.loads(zlib.decompress(row['data']))
        except (ValueError, TypeError, zlib.error):
            continue
        histories[row['note_id']].append((row, note, stamp))
    completed = []
    historical = []
    fallback = []
    for identifier, note in current.items():
        snapshots = histories[identifier]
        previous = None
        latest = None
        finished = None
        for row, snapshot, stamp in snapshots:
            # Baselines help verify a transition but imports never establish its day.
            if row['actor'] in ('user', 'Obsidian'):
                if start <= stamp < end:
                    if snapshot.get('properties', {}).get('status') != 'done':
                        finished = None  # opened again, for example with "Geri al"
                    elif previous and previous.get('properties', {}).get('status') in ('todo', 'doing', 'blocked'):
                        finished = task_item(snapshot, row['revision'], row['at'])
                latest = (row, snapshot)
            previous = snapshot
        if finished:
            completed.append(finished)
        if latest:
            row, snapshot = latest
            if not snapshot.get('archived') and snapshot.get('properties', {}).get('status') in ('todo', 'doing', 'blocked'):
                historical.append(task_item(snapshot, row['revision'], row['at']))
        elif not note.get('archived') and note.get('properties', {}).get('status') in ('todo', 'doing', 'blocked'):
            fallback.append(task_item(note))
    return {'completed': section(completed),
            'remaining': {'historical': section(historical), 'current': section(fallback),
                          'historical_label': 'Seçilen gün sonundaki kayıtlı açık görevler',
                          'current_label': 'Geçmiş gün durumu doğrulanamayan, şu anda açık görevler'}}


def work_by_project(work):
    """The day's conversations under their projects, busiest first. Scripts give the same order dozens of times; that is one line."""
    projects = {}
    for s in work:
        project = projects.setdefault(s['project'], {'project': s['project'], 'messages': 0, 'sessions': 0, 'lines': {}})
        project['messages'] += s['messages']
        project['sessions'] += 1
        line = project['lines'].setdefault((s['agent'], s['kind'] or s['source']['hash']),
                                           {**{k: s[k] for k in ('agent', 'title', 'yours', 'first_at', 'last_at', 'source')}, 'messages': 0, 'sessions': 0})
        line['messages'] += s['messages']
        line['sessions'] += 1
        line['last_at'] = max(line['last_at'], s['last_at'])
    result = []
    for project in sorted(projects.values(), key=lambda p: (not p['project'], -p['messages'])):
        lines = sorted(project.pop('lines').values(), key=lambda x: (not x['yours'], -x['messages']))
        result.append({**project, 'items': lines[:12], 'lines_total': len(lines)})
    return result


@router.get('/api/day-summary')
def day_summary_answer(day: str):
    if STORE is None:
        raise HTTPException(503, 'Gün özeti henüz hazır değil.')
    return answer(STORE, ('day-summary', day), ('notes', 'conversations', 'calendar'), lambda: day_summary(day))


def day_work(day):
    """The day's conversations, the person's own first, and the number of messages. What only a helper of an agent noted is part
    of the work of that agent and not listed; nor is a conversation that says nothing, or only "stop"."""
    known, work, messages = sessions_by_id(STORE), [], 0
    for r in day_sessions(STORE, day, day):
        session = known.get((r['agent'], r['session_id']))
        if not session:
            continue
        messages += r['messages']
        held, title, project = session['held'], session['title'], session['project'] or ''
        if held and title != UNNAMED and (project or not STOP.match(title)):
            at = moment(r['first_at'])
            work.append({'agent': r['agent'], 'title': title, 'project': project, 'yours': held == 'person', 'kind': session['kind'], 'messages': r['messages'],
                         'first_at': at, 'last_at': moment(r['last_at']),
                         'source': {'hash': session['hash'], 'turn_idx': r['first_turn'], 'session_id': r['session_id'], 'agent': r['agent'], 'at': at}})
    return sorted(work, key=lambda s: (not s['yours'], -s['messages'])), messages


def day_summary(day: str):
    try:
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', day):
            raise ValueError()
        selected = date.fromisoformat(day)
        start = datetime.combine(selected, time.min, TZ).astimezone(timezone.utc)
    except (ValueError, OverflowError):
        raise HTTPException(400, 'Gün YYYY-AA-GG biçiminde geçerli bir tarih olmalı.')
    end = start + timedelta(days=1)
    work, message_total = day_work(day)
    decisions = decision_days().get(day, [])
    tasks = task_sections(STORE, start, end)
    journals = []
    for note in STORE.records():
        props = note.get('properties', {})
        if note.get('entity_type') == 'journal' and props.get('day') == day and not note.get('archived'):
            journals.append({'id': note['id'], 'title': note.get('title', ''), 'body': note.get('body', ''),
                             'mood': props.get('mood', ''), 'highlights': props.get('highlights', []),
                             'mood_origin': 'manual', 'source': {'note_id': note['id'], 'revision': note.get('revision')}})
    return {'day': day, 'timezone': 'Europe/Istanbul', 'title': 'Günden kalanlar',
            'calendar_available': reader(STORE) is not None, 'messages_total': message_total,
            'work': {**section(work), 'yours': sum(s['yours'] for s in work), 'agents': len({s['agent'] for s in work}), 'projects': work_by_project(work)}, 'decisions': section(decisions), 'tasks': tasks,
            'journal': section(journals), 'generated': False}

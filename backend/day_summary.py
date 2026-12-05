"""Bounded, source-grounded daily recap. Never generates prose or mood."""
import json
import re
import sqlite3
import zlib
from collections import defaultdict
from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone

from fastapi import APIRouter, HTTPException
from .calendar_index import TZ, instant
from .sources import codex_metadata, codex_origin, source_origin, noise
from .core import project_for

router = APIRouter()
STORE = None
LIMIT = 8


def setup(store):
    global STORE
    STORE = store


def clean_title(value):
    """Drop request envelopes instead of presenting them as conversation titles."""
    text = str(value or '').strip()
    if noise(text):
        return 'Arka plan çalışması'
    request = re.search(r'##\s*My request\s*:\s*(.*)', text, re.S | re.I)
    if request:
        text = request.group(1).strip()
    elif re.match(r'#+\s*Referenced (?:chats|ChatGPT)', text, re.I):
        text = ''
    text = re.sub(r'\[([^\]]+)\]\((?:thread|chatgpt-conversation|appshot)://[^)]+\)', r'\1', text)
    text = re.sub(r'<appshot\b[^>]*>.*?</appshot>|<appshot\b[^>]*/?>|\[appshot:[^\]]*\]', '', text, flags=re.I | re.S).strip()
    text = re.sub(r'^\s*#+\s*(?:User request|Kullanıcı isteği)\s*[:\n]*', '', text, flags=re.I)
    if re.search(r'AGENTS\.md|<environment_context>|<INSTRUCTIONS>|^#?\s*(?:Instructions|Talimatlar)|^The following is the Codex', text, re.I):
        match = re.search(r'</(?:environment_context|INSTRUCTIONS)>\s*(.+)', text, re.S)
        text = match.group(1).strip() if match else ''
        if '<' in text or re.search(r'AGENTS\.md|instructions', text, re.I):
            text = ''
    return re.sub(r'\s+', ' ', text)[:160] or 'Başlıksız konuşma'


def pointer(row):
    return {k: row[k] for k in ('hash', 'turn_idx', 'session_id', 'agent', 'at')}


def activity_title(value):
    text = clean_title(value)
    text = re.sub(r'^(?:selam\s+)?(?:kanka|aga)[,\s]+', '', text, flags=re.I)
    text = re.sub(r'^(?:senden isteğim|isteğim)\s+', '', text, flags=re.I)
    text = re.sub(r'\s+["\']?(?:[A-Z]:\\|\\\\\?\\).*', '', text)
    return re.split(r'(?<=[.!?])\s+', text, maxsplit=1)[0][:120].strip()


def work_metadata(db, group, native):
    """Choose useful existing metadata across snapshots of the same actual session."""
    captures = [dict(r) for r in db.execute('''SELECT DISTINCT title,project,cwd FROM conversations
        WHERE agent=? AND session_id=?''', (group['agent'], group['session_id']))]
    meta = native.get(group['session_id'], {}) if group['agent'] == 'Codex' else {}
    origin = codex_origin(meta) if meta else {}
    if origin.get('kind') == 'agent_task':
        return None
    candidates = []
    placeholders = {'Konuşma', 'Başlıksız konuşma', 'Arka plan çalışması', 'Referenced chats with Codex'}
    for capture in captures + ([meta] if meta.get('title') else []):
        raw = capture.get('title', '')
        title = activity_title(raw)
        if title in placeholders or not title or noise(raw):
            continue
        # Prefer a direct work request over a wrapper or conversational greeting.
        score = (not bool(re.search(r'Referenced |oyunumuzu hatırlıyor|selam', raw, re.I)), len(title))
        candidates.append((score, title, capture))
    if not candidates:
        return None
    _, title, chosen = max(candidates, key=lambda item: item[0])
    cwd = chosen.get('cwd') or next((c['cwd'] for c in captures if c.get('cwd')), '')
    project = chosen.get('project') or next((c['project'] for c in captures if c.get('project')), '')
    project_origin = 'conversation'
    if not project:
        projects = db.execute('''WITH approved AS MATERIALIZED (
            SELECT data FROM notes WHERE json_extract(data,'$.status')='Geçerli'
              AND json_extract(data,'$.reviewed_by')='explicit_user_evidence'
              AND coalesce(json_extract(data,'$.excluded_curation'),0)=0)
            SELECT json_extract(n.data,'$.project') project,COUNT(*) evidence_count
            FROM approved n,json_each(n.data,'$.sources') s
            LEFT JOIN conversation_aliases a ON a.hash=json_extract(s.value,'$.conversation')
            JOIN conversations c ON c.hash=coalesce(a.target,json_extract(s.value,'$.conversation'))
            WHERE c.agent=? AND c.session_id=?
            GROUP BY project ORDER BY evidence_count DESC,project LIMIT 1''',
            (group['agent'], group['session_id'])).fetchone()
        if projects and projects['project']:
            project = projects['project']
            project_origin = 'linked_approved_records'
        elif cwd:
            project = project_for({'cwd': cwd, 'title': title})
            project_origin = 'conversation_path'
    # Stop-only commands without any scoped work stay in the original calendar.
    if not cwd and not project and re.match(r'^(?:dur|stop|iptal|kapat)\b', title, re.I):
        return None
    return {'title': title, 'project': project, 'project_origin': project_origin, 'cwd': cwd}


def section(items):
    return {'items': items[:LIMIT], 'total': len(items), 'limit': LIMIT}


def task_item(note, revision=None, at=None):
    props = note.get('properties', {})
    return {'id': note['id'], 'title': clean_title(note.get('title')), 'project': note.get('project', ''),
            'status': props.get('status'), 'due_date': props.get('due_date', ''),
            'blocker': str(props.get('blocker', ''))[:300],
            'source': {'note_id': note['id'], 'revision': revision or note.get('revision'), 'at': at}}


def task_sections(store, start, end):
    # Fetch only task revisions, not conversation bodies or unrelated records.
    current = {n['id']: n for n in (json.loads(row[0]) for row in store.db.execute('''
        SELECT json_remove(data,'$.body','$.sources','$.history','$.quote') FROM notes
        WHERE json_extract(data,'$.entity_type')='task' '''))}
    histories = defaultdict(list)
    for row in store.db.execute('''SELECT r.* FROM note_revisions r JOIN notes n ON n.id=r.note_id
            WHERE json_extract(n.data,'$.entity_type')='task' AND r.at<?
            AND (r.at>=? OR r.revision=(SELECT MAX(p.revision) FROM note_revisions p
                WHERE p.note_id=r.note_id AND p.at<?)
                OR r.revision=(SELECT MAX(p.revision) FROM note_revisions p
                WHERE p.note_id=r.note_id AND p.at<? AND p.actor IN ('user','Obsidian')))
            ORDER BY r.note_id,r.revision''',
            (end.isoformat(), start.isoformat(), start.isoformat(), start.isoformat())):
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
        for row, snapshot, stamp in snapshots:
            # Baselines help verify a transition but imports never establish its day.
            if row['actor'] in ('user', 'Obsidian'):
                if (start <= stamp < end and snapshot.get('properties', {}).get('status') == 'done'
                        and previous and previous.get('properties', {}).get('status') in ('todo', 'doing', 'blocked')):
                    completed.append(task_item(snapshot, row['revision'], row['at']))
                latest = (row, snapshot)
            previous = snapshot
        if latest:
            row, snapshot = latest
            if not snapshot.get('archived') and snapshot.get('properties', {}).get('status') in ('todo', 'doing', 'blocked'):
                historical.append(task_item(snapshot, row['revision'], row['at']))
        elif not note.get('archived') and note.get('properties', {}).get('status') in ('todo', 'doing', 'blocked'):
            fallback.append(task_item(note))
    # One task may be completed more than once in a day; the visible total is tasks.
    completed = list({n['id']: n for n in completed}.values())
    return {'completed': section(completed),
            'remaining': {'historical': section(historical), 'current': section(fallback),
                          'historical_label': 'Seçilen gün sonundaki kayıtlı açık görevler',
                          'current_label': 'Geçmiş gün durumu doğrulanamayan, şu anda açık görevler'}}


@router.get('/api/day-summary')
def day_summary(day: str):
    try:
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', day):
            raise ValueError()
        selected = date.fromisoformat(day)
    except ValueError:
        raise HTTPException(400, 'Gün YYYY-AA-GG biçiminde geçerli bir tarih olmalı.')
    if STORE is None:
        raise HTTPException(503, 'Gün özeti henüz hazır değil.')
    start = datetime.combine(selected, time.min, TZ).astimezone(timezone.utc)
    end = start + timedelta(days=1)
    work = []
    work_total = 0
    decisions = []
    message_total = 0
    calendar_available = (STORE.base / 'calendar.sqlite').is_file()
    with STORE.lock:
        if calendar_available:
            # Dedicated read-only connection avoids attaching a DB to shared Store state.
            with closing(sqlite3.connect((STORE.base / 'gabios.sqlite').resolve().as_uri() + '?mode=ro', uri=True)) as db:
                db.row_factory = sqlite3.Row
                db.execute('ATTACH DATABASE ? AS cal', ((STORE.base / 'calendar.sqlite').resolve().as_uri() + '?mode=ro',))
                message_total = db.execute('SELECT COUNT(*) FROM cal.messages WHERE day=?', (day,)).fetchone()[0]
                try:
                    native_metadata = codex_metadata()
                except (OSError, sqlite3.Error):
                    native_metadata = {}
                groups = db.execute('''SELECT agent,session_id,COUNT(*) messages,MIN(at) first_at,MAX(at) last_at
                    FROM cal.messages WHERE day=? GROUP BY agent,session_id ORDER BY first_at,agent,session_id''', (day,)).fetchall()
                for group in groups:
                    metadata = work_metadata(db, group, native_metadata)
                    if metadata is None:
                        continue
                    work_total += 1
                    if len(work) >= LIMIT:
                        continue
                    first = db.execute('''SELECT m.hash,m.turn_idx,m.session_id,m.agent,m.at
                        FROM cal.messages m
                        WHERE m.day=? AND m.agent=? AND m.session_id=? ORDER BY m.at,m.id LIMIT 1''',
                                       (day, group['agent'], group['session_id'])).fetchone()
                    work.append({**dict(group), **metadata,
                                 'source': pointer(first)})
                # Decisions are dated by exact human source turns, never record imports/updates.
                rows = db.execute('''WITH eligible AS MATERIALIZED (
                    SELECT id,data FROM notes
                    WHERE json_extract(data,'$.status')='Geçerli'
                      AND json_extract(data,'$.reviewed_by')='explicit_user_evidence'
                      AND coalesce(json_extract(data,'$.entity_type'),'')=''
                      AND coalesce(json_extract(data,'$.excluded_curation'),0)=0
                      AND coalesce(json_extract(data,'$.superseded_by'),'')=''
                      AND coalesce(json_extract(data,'$.archived'),0)=0),
                    dated AS MATERIALIZED (
                    SELECT m.hash,m.turn_idx,m.session_id,m.agent,m.at
                    FROM cal.messages m WHERE m.day=? AND m.role='user'),
                    evidence AS MATERIALIZED (
                    SELECT n.id,json_extract(n.data,'$.title') title,json_extract(n.data,'$.project') project,
                        coalesce(a.target,json_extract(s.value,'$.conversation')) hash,json_extract(s.value,'$.turn') turn_idx,
                        json_extract(s.value,'$.quote') quote,json_extract(s.value,'$.source_origin') evidence_origin
                    FROM eligible n,json_each(n.data,'$.sources') s
                    LEFT JOIN conversation_aliases a ON a.hash=json_extract(s.value,'$.conversation')
                    WHERE length(json_extract(s.value,'$.quote'))>0)
                    SELECT DISTINCT e.id,e.title,e.project,m.hash,m.turn_idx,m.session_id,m.agent,m.at,
                    e.evidence_origin,
                    json_extract(c.messages,'$['||m.turn_idx||'].source_origin') turn_origin,
                    NULL conversation_origin
                    FROM evidence e JOIN dated m ON m.hash=e.hash AND m.turn_idx=e.turn_idx
                    JOIN conversations c ON c.hash=m.hash
                    WHERE instr(json_extract(c.messages,'$['||m.turn_idx||'].text'),e.quote)>0
                    ORDER BY m.at,e.id''', (day,)).fetchall()
                seen = set()
                for row in rows:
                    stored = next((json.loads(row[key]) for key in ('turn_origin', 'conversation_origin', 'evidence_origin') if row[key]), None)
                    if row['agent'] == 'Codex':
                        if native_metadata is None:
                            try:
                                native_metadata = codex_metadata()
                            except (OSError, sqlite3.Error):
                                native_metadata = {}
                        origin = source_origin({'agent': row['agent'], 'session_id': row['session_id'], 'source_origin': stored},
                                               {'source_origin': stored}, native_metadata)
                    else:
                        origin = stored or {}
                    if origin.get('kind') not in ('human', 'user_role') or row['agent'] == 'Codex' and origin.get('kind') != 'human':
                        continue
                    if row['id'] not in seen:
                        seen.add(row['id'])
                        decisions.append({'id': row['id'], 'title': clean_title(row['title']),
                                          'project': row['project'], 'source': pointer(row)})
        tasks = task_sections(STORE, start, end)
        journals = []
        for row in STORE.db.execute('''SELECT data FROM notes WHERE json_extract(data,'$.entity_type')='journal'
                AND json_extract(data,'$.properties.day')=? AND coalesce(json_extract(data,'$.archived'),0)=0''', (day,)):
            note = json.loads(row['data'])
            props = note.get('properties', {})
            journals.append({'id': note['id'], 'title': note.get('title', ''), 'body': note.get('body', ''),
                             'mood': props.get('mood', ''), 'highlights': props.get('highlights', []),
                             'mood_origin': 'manual', 'source': {'note_id': note['id'], 'revision': note.get('revision')}})
    return {'day': day, 'timezone': 'Europe/Istanbul', 'title': 'Günden kalanlar',
            'calendar_available': calendar_available, 'messages_total': message_total,
            'work': {**section(work), 'total': work_total}, 'decisions': section(decisions), 'tasks': tasks,
            'journal': section(journals), 'generated': False}

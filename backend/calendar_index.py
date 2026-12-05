"""Incremental calendar of visible messages, with durable source coverage.

Dates always come from message timestamps. Undated messages stay in the source
archive. Schema migrations rebuild only this derived index, never originals.
"""
import hashlib
import json
import math
import re
import sqlite3
import threading
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException

router = APIRouter()
DB = None
STATE = {
    'running': False, 'done': 0, 'total': 0, 'unknown_dates': 0,
    'dated_source_turns': 0, 'source_turns': 0, 'timeline_events': 0, 'errors': 0,
    'counter_semantics': 'One current snapshot per session; timeline_events counts exact distinct events.',
}
TZ = ZoneInfo('Europe/Istanbul')
INDEX_VERSION = 4


def instant(value):
    if value is None or value == '' or isinstance(value, bool):
        return None
    try:
        number = float(str(value))
        if not math.isfinite(number):
            return None
        return datetime.fromtimestamp(number / 1000 if abs(number) > 1e11 else number, tz=timezone.utc)
    except (ValueError, TypeError, OverflowError, OSError):
        try:
            result = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
            return result if result.tzinfo else result.replace(tzinfo=timezone.utc)
        except (ValueError, TypeError):
            return None


def precise_time(value, date):
    """Preserve sub-microsecond identity even when display dates round it."""
    raw = str(value)
    try:
        number = Decimal(raw)
        if number.is_finite():
            epoch = number / 1000 if abs(number) > Decimal('1e11') else number
            return format(epoch.normalize(), 'f')
    except InvalidOperation:
        pass
    standard = re.fullmatch(
        r'\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,](\d+))?(?:Z|[+-]\d{2}:\d{2})?', raw)
    if standard:
        whole = date.astimezone(timezone.utc).replace(microsecond=0) - datetime(1970, 1, 1, tzinfo=timezone.utc)
        epoch = Decimal(whole.days * 86400 + whole.seconds)
        fraction = standard.group(1)
        if fraction:
            epoch += Decimal('0.' + fraction)
        return format(epoch.normalize(), 'f')
    # Other ISO forms accepted by datetime keep their exact original spelling.
    return date.astimezone(timezone.utc).isoformat() + '|' + raw


def prepare_index(path):
    """Derived index only. A schema change rebuilds it from the conversation store."""
    with closing(sqlite3.connect(path, timeout=30)) as db:
        db.executescript('PRAGMA journal_mode=WAL;PRAGMA journal_size_limit=67108864;'
                         'CREATE TABLE IF NOT EXISTS calendar_meta(key TEXT PRIMARY KEY,value TEXT);')
        stored = db.execute("SELECT value FROM calendar_meta WHERE key='version'").fetchone()
        if not stored or int(stored[0]) != INDEX_VERSION:
            # Version 2 kept one source row per retained snapshot and turn; it is rebuilt.
            for table in ('message_sources', 'messages', 'indexed'):
                db.execute(f'DROP TABLE IF EXISTS {table}')
            db.execute("INSERT OR REPLACE INTO calendar_meta VALUES('version',?)", (str(INDEX_VERSION),))
            db.commit()
            db.execute('VACUUM')
        db.executescript('''
            CREATE TABLE IF NOT EXISTS indexed(
                agent TEXT,session_id TEXT,hash TEXT,source_turns INTEGER NOT NULL DEFAULT 0,
                dated_turns INTEGER NOT NULL DEFAULT 0,unknown_dates INTEGER NOT NULL DEFAULT 0,
                error TEXT NOT NULL DEFAULT '',PRIMARY KEY(agent,session_id)) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS messages(
                id TEXT PRIMARY KEY,day TEXT,at TEXT,agent TEXT,session_id TEXT,
                hash TEXT,turn_idx INTEGER,role TEXT,preview TEXT,title TEXT,origin TEXT NOT NULL DEFAULT '') WITHOUT ROWID;
            CREATE INDEX IF NOT EXISTS days ON messages(day,at);
            CREATE INDEX IF NOT EXISTS message_session ON messages(agent,session_id);
            CREATE INDEX IF NOT EXISTS day_sessions ON messages(day,agent,session_id);
        ''')
        db.commit()


def coverage(db):
    row = db.execute('''
        SELECT COUNT(*) sessions, COALESCE(SUM(source_turns),0),
               COALESCE(SUM(dated_turns),0), COALESCE(SUM(unknown_dates),0),
               COALESCE(SUM(CASE WHEN error<>'' THEN 1 ELSE 0 END),0)
        FROM indexed
    ''').fetchone()
    return {
        'snapshots': row[0], 'source_turns': row[1], 'dated_source_turns': row[2],
        'unknown_dates': row[3], 'errors': row[4],
        'timeline_events': db.execute('SELECT COUNT(*) FROM messages').fetchone()[0],
    }


def update_index(base, path, state=None):
    """Reindex only sessions whose current snapshot hash changed."""
    state = STATE if state is None else state
    state.update(running=True, done=0)
    try:
        with closing(sqlite3.connect(path, timeout=30)) as out, closing(sqlite3.connect(
            (Path(base) / 'gabios.sqlite').resolve().as_uri() + '?mode=ro', uri=True, timeout=30
        )) as source:
            out.execute('PRAGMA busy_timeout=30000')
            source.row_factory = sqlite3.Row
            state.update(coverage(out))
            known = {(r[0], r[1]): r[2] for r in out.execute("SELECT agent,session_id,hash FROM indexed WHERE error=''")}
            # Only identifiers are read for the change check; bodies are fetched per changed session.
            current = source.execute('SELECT hash,agent,session_id,title FROM conversations').fetchall()
            state['total'] = len(current)
            live = set()
            for row in current:
                key = (row['agent'], row['session_id'])
                live.add(key)
                if known.get(key) == row['hash']:
                    state['done'] += 1
                    continue
                source_turns = dated = unknown = 0
                try:
                    body = source.execute('SELECT messages FROM conversations WHERE hash=?', (row['hash'],)).fetchone()
                    turns = json.loads(body[0]) if body else []
                    if not isinstance(turns, list):
                        raise ValueError('Visible message snapshot is not a list')
                    occurrences = defaultdict(int)
                    out.execute('SAVEPOINT snapshot')
                    out.execute('DELETE FROM messages WHERE agent=? AND session_id=?', key)
                    for i, turn in enumerate(turns):
                        if not isinstance(turn, dict) or turn.get('role') not in ('user', 'assistant'):
                            raise ValueError(f'Invalid visible message at turn {i}')
                        source_turns += 1
                        date = instant(turn.get('time'))
                        if date is None:
                            unknown += 1
                            continue
                        dated += 1
                        text = str(turn.get('text') or '')
                        content = [row['agent'], row['session_id'], turn['role'], text,
                                   turn.get('exact_signature', ''), turn.get('attachments') or [], precise_time(turn.get('time'), date)]
                        signature = json.dumps(content, ensure_ascii=False, separators=(',', ':'), sort_keys=True)
                        # Identical repeated turns within a session remain separate events.
                        occurrence = occurrences[signature]
                        occurrences[signature] += 1
                        identity = hashlib.sha256(json.dumps([content, occurrence], ensure_ascii=False, separators=(',', ':'), sort_keys=True).encode()).hexdigest()[:32]
                        out.execute('''INSERT OR REPLACE INTO messages
                            (id,day,at,agent,session_id,hash,turn_idx,role,preview,title,origin)
                            VALUES(?,?,?,?,?,?,?,?,?,?,?)''',
                            (identity, date.astimezone(TZ).date().isoformat(), date.astimezone(timezone.utc).isoformat(),
                             row['agent'], row['session_id'], row['hash'], i, turn['role'], text[:450], row['title'],
                             (turn.get('source_origin') or {}).get('kind', '')))
                    out.execute('''INSERT OR REPLACE INTO indexed
                        (agent,session_id,hash,source_turns,dated_turns,unknown_dates,error) VALUES(?,?,?,?,?,?,?)''',
                        (*key, row['hash'], source_turns, dated, unknown, ''))
                    out.execute('RELEASE snapshot')
                    out.commit()
                except Exception as error:
                    try:
                        out.execute('ROLLBACK TO snapshot')
                        out.execute('RELEASE snapshot')
                    except sqlite3.OperationalError:
                        out.rollback()
                    out.execute('''INSERT OR REPLACE INTO indexed
                        (agent,session_id,hash,source_turns,dated_turns,unknown_dates,error) VALUES(?,?,?,?,?,?,?)''',
                        (*key, row['hash'], 0, 0, 0, str(error)[:250]))
                    out.commit()
                    state['error'] = str(error)[:250]
                state['done'] += 1
                if state['done'] % 100 == 0:
                    state.update(coverage(out))
            for key in set(known) - live:
                out.execute('DELETE FROM messages WHERE agent=? AND session_id=?', key)
                out.execute('DELETE FROM indexed WHERE agent=? AND session_id=?', key)
            out.commit()
            state.update(coverage(out))
            if not state['errors']:
                state.pop('error', None)
            state['updated_at'] = datetime.now(timezone.utc).isoformat()
    except Exception as error:
        state['errors'] = state.get('errors', 0) + 1
        state['error'] = str(error)[:250]
    finally:
        state['running'] = False
    return state


def setup(store):
    global DB
    DB = store.base / 'calendar.sqlite'
    prepare_index(DB)
    with closing(sqlite3.connect(DB, timeout=30)) as db:
        STATE.update(coverage(db))

    def loop():
        last = (STATE.get('timeline_events'), STATE.get('snapshots'))
        while True:
            update_index(store.base, DB)
            # Tell open interfaces that dated messages changed (SSE 'update').
            current = (STATE.get('timeline_events'), STATE.get('snapshots'))
            if current != last:
                store.revision += 1
            last = current
            threading.Event().wait(20 if STATE.get('done', 0) < STATE.get('total', 0) else 60)

    threading.Thread(target=loop, name='calendar-index', daemon=True).start()


@router.get('/api/calendar')
def calendar(month: str, day: str = '', offset: int = 0, limit: int = 40):
    if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', month) or month.startswith('0000'):
        raise HTTPException(400, 'Ay YYYY-AA biçiminde olmalıdır.')
    if day:
        try:
            if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', day):
                raise ValueError()
            datetime.strptime(day, '%Y-%m-%d')
        except ValueError:
            raise HTTPException(400, 'Geçerli bir gün seçilmelidir.')
    limit = max(1, min(80, limit))
    offset = max(0, offset)
    with closing(sqlite3.connect(DB, timeout=30)) as db:
        db.row_factory = sqlite3.Row
        days = {r['day']: {'messages': r['messages']} for r in db.execute(
            'SELECT day,COUNT(*) messages FROM messages WHERE day>=? AND day<=? GROUP BY day',
            (month + '-01', month + '-31'))}
        total = db.execute('SELECT COUNT(*) FROM messages WHERE day=?', (day,)).fetchone()[0]
        items = [dict(r) for r in db.execute('''
            SELECT id,day,at,agent,session_id,hash,turn_idx,role,preview,title,origin,1 source_count
            FROM messages m WHERE day=? ORDER BY at,id LIMIT ? OFFSET ?
        ''', (day, limit, offset))]
    return {'days': days, 'items': items, 'total': total,
            'indexing': STATE['running'], 'state': STATE.copy()}

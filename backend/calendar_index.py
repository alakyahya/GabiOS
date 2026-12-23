"""Calendar of visible messages: which session wrote how much on which day, and the messages of a day in order.

Dates always come from message timestamps; undated messages stay in the conversations. The calendar is derived from
the conversations alone, so a change of its form simply builds it again.
"""
import math
import re
import sqlite3
import threading
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException

from .core import ISTANBUL as TZ, unpack
from .readcache import answer, breathe, remember
from .sources import BRIEF, said

router = APIRouter()
STORE = None
NAME = 'calendar.sqlite'
INDEX_VERSION = 6
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
STATE = {'running': False, 'done': 0, 'total': 0}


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


def moment(at):
    """The stored time (microseconds since 1970) as ISO text."""
    return (EPOCH + timedelta(microseconds=at)).isoformat()


def connect(path):
    db = sqlite3.connect(path, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA synchronous=NORMAL')  # derived data: a power cut costs at most a rebuild
    return db


def prepare_index(path):
    with closing(connect(path)) as db:
        db.executescript('PRAGMA journal_mode=WAL;PRAGMA journal_size_limit=67108864;'
                         'CREATE TABLE IF NOT EXISTS calendar_meta(key TEXT PRIMARY KEY,value TEXT);')
        stored = db.execute("SELECT value FROM calendar_meta WHERE key='version'").fetchone()
        if not stored or int(stored[0]) != INDEX_VERSION:
            for (table,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT IN ('calendar_meta') AND name NOT LIKE 'sqlite_%'").fetchall():
                db.execute(f'DROP TABLE "{table}"')
            db.execute("INSERT OR REPLACE INTO calendar_meta VALUES('version',?)", (str(INDEX_VERSION),))
            db.commit()
            db.execute('VACUUM')
        # A session's agent, name and title are kept once; its days carry the totals every calendar view adds up.
        db.executescript('''
            CREATE TABLE IF NOT EXISTS sessions(
                id INTEGER PRIMARY KEY,agent TEXT NOT NULL,session_id TEXT NOT NULL,hash TEXT NOT NULL,
                source_turns INTEGER NOT NULL DEFAULT 0,unknown_dates INTEGER NOT NULL DEFAULT 0,
                error TEXT NOT NULL DEFAULT '',UNIQUE(agent,session_id));
            CREATE TABLE IF NOT EXISTS messages(
                day TEXT NOT NULL,at INTEGER NOT NULL,session INTEGER NOT NULL,turn INTEGER NOT NULL,
                role TEXT NOT NULL,origin TEXT NOT NULL DEFAULT '',preview TEXT NOT NULL,
                PRIMARY KEY(day,at,session,turn)) WITHOUT ROWID;
            CREATE INDEX IF NOT EXISTS session_messages ON messages(session,turn);
            CREATE TABLE IF NOT EXISTS day_sessions(
                day TEXT NOT NULL,session INTEGER NOT NULL,messages INTEGER NOT NULL,
                first_at INTEGER NOT NULL,last_at INTEGER NOT NULL,first_turn INTEGER NOT NULL,
                PRIMARY KEY(day,session)) WITHOUT ROWID;
            CREATE INDEX IF NOT EXISTS session_days ON day_sessions(session);
        ''')
        db.commit()


def dated(turns):
    """(turn -> row of `messages` without its session, number of undated turns)"""
    rows, unknown = {}, 0
    if not isinstance(turns, list):
        raise ValueError('Visible message snapshot is not a list')
    for i, turn in enumerate(turns):
        if not isinstance(turn, dict) or turn.get('role') not in ('user', 'assistant'):
            raise ValueError(f'Invalid visible message at turn {i}')
        date = instant(turn.get('time'))
        if date is None:
            unknown += 1
            continue
        text = str(turn.get('text') or '')
        rows[i] = (date.astimezone(TZ).date().isoformat(), (date - EPOCH) // timedelta(microseconds=1), turn['role'],
                   (turn.get('source_origin') or {}).get('kind', ''), (said(text) if turn['role'] == 'user' else text)[:450])
    return rows, unknown


def write_session(out, session, rows):
    """A growing session changes only its last messages, so only what differs is written."""
    old = {r[0]: tuple(r)[1:] for r in out.execute('SELECT turn,day,at,role,origin,preview FROM messages WHERE session=?', (session,))}
    out.executemany('DELETE FROM messages WHERE session=? AND turn=?', [(session, turn) for turn in old if rows.get(turn) != old[turn]])
    out.executemany('INSERT INTO messages(session,turn,day,at,role,origin,preview) VALUES(?,?,?,?,?,?,?)',
                    [(session, turn, *row) for turn, row in rows.items() if old.get(turn) != row])
    days = {}
    for turn, (day, at, *_) in rows.items():
        entry = days.setdefault(day, [0, at, at, turn])
        entry[0] += 1
        if at < entry[1]:
            entry[1], entry[3] = at, turn
        entry[2] = max(entry[2], at)
    out.execute('DELETE FROM day_sessions WHERE session=?', (session,))
    out.executemany('INSERT INTO day_sessions VALUES(?,?,?,?,?,?)', [(day, session, *entry) for day, entry in days.items()])


def update_index(store, path, state=None):
    """Read the sessions whose snapshot changed since the last pass. True when the calendar moved."""
    state = STATE if state is None else state
    state.update(running=True, done=0)
    moved = 0
    try:
        with closing(connect(path)) as out:
            known = {(r['agent'], r['session_id']): r for r in out.execute('SELECT * FROM sessions')}
            current = store.sessions()
            changed = [r for r in current if (k := known.get((r['agent'], r['session_id']))) is None or k['hash'] != r['hash'] or k['error']]
            state['total'] = len(changed)
            for row in changed:
                key = (row['agent'], row['session_id'])
                body = store.reader().execute('SELECT messages FROM conversations WHERE hash=?', (row['hash'],)).fetchone()
                if body:  # otherwise it was captured again meanwhile; the next pass reads that
                    out.execute('SAVEPOINT session')
                    try:
                        turns = unpack(body[0])
                        rows, unknown = dated(turns)
                        found = known.get(key)
                        session = found['id'] if found else out.execute('INSERT INTO sessions(agent,session_id,hash) VALUES(?,?,?)', (*key, '')).lastrowid
                        write_session(out, session, rows)
                        out.execute("UPDATE sessions SET hash=?,source_turns=?,unknown_dates=?,error='' WHERE id=?", (row['hash'], len(turns), unknown, session))
                    except (ValueError, TypeError) as error:
                        out.execute('ROLLBACK TO session')
                        out.execute('INSERT INTO sessions(agent,session_id,hash,error) VALUES(?,?,?,?) ON CONFLICT(agent,session_id) DO UPDATE SET hash=excluded.hash,error=excluded.error',
                                    (*key, row['hash'], str(error)[:250] or 'okunamadı'))
                        state['error'] = str(error)[:250]
                    out.execute('RELEASE session')
                    moved += 1
                state['done'] += 1
                if state['done'] % 100 == 0:
                    out.commit()
                breathe()
            alive = {(r['agent'], r['session_id']) for r in current}
            for key, row in known.items():
                if key not in alive:
                    for table in ('messages', 'day_sessions'):
                        out.execute(f'DELETE FROM {table} WHERE session=?', (row['id'],))
                    out.execute('DELETE FROM sessions WHERE id=?', (row['id'],))
                    moved += 1
            out.commit()
            state['unknown_dates'], state['errors'] = out.execute("SELECT coalesce(sum(unknown_dates),0),coalesce(sum(error<>''),0) FROM sessions").fetchone()
            if not state['errors']:
                state.pop('error', None)
    finally:
        state['running'] = False
    return moved > 0


def setup(store):
    global STORE
    STORE = store
    path = store.base / NAME
    prepare_index(path)

    def loop():
        wake, seen = threading.Event(), None
        store.listeners.add(wake.set)
        while True:
            wake.clear()
            version = store.version('conversations')
            if version != seen:
                try:
                    if update_index(store, path):
                        store.changed('calendar')
                    seen = version
                except sqlite3.Error as error:
                    STATE['error'] = str(error)[:250]
                    wake.wait(60)
                    continue
            wake.wait()
            time.sleep(1)  # one scan captures several sessions; they are read together

    threading.Thread(target=loop, name='calendar-index', daemon=True).start()


def reader(store):
    """This thread's connection to the calendar; None where it was never built."""
    try:
        return store.reader(NAME)
    except sqlite3.OperationalError:
        return None


def sessions_by_id(store):
    """The current conversation of every (agent, session id)."""
    return remember(store, 'sessions-by-id', ('conversations',), lambda: {(r['agent'], r['session_id']): r for r in store.sessions()})


def day_sessions(store, first, last):
    """(day, agent, session id, messages, first at, last at, first turn) of every session between two days."""
    db = reader(store)
    return db.execute('''SELECT d.day,s.agent,s.session_id,d.messages,d.first_at,d.last_at,d.first_turn
        FROM day_sessions d JOIN sessions s ON s.id=d.session WHERE d.day BETWEEN ? AND ? ORDER BY d.day,d.first_at,d.session''', (first, last)).fetchall() if db else []


def message_days(store):
    """Messages per day, for every day that has any."""
    def build():
        db = reader(store)
        return dict(db.execute('SELECT day,SUM(messages) FROM day_sessions GROUP BY day').fetchall()) if db else {}
    return remember(store, 'message-days', ('calendar',), build)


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

    def build():
        counts = message_days(STORE)
        items, total = [], 0
        if counts.get(day):
            # What the person wrote and was answered; the talk of scripts and agents only on a day that has nothing else.
            db, sessions = reader(STORE), sessions_by_id(STORE)
            held = {r['session']: (r['messages'], sessions.get((r['agent'], r['session_id']), {}).get('held', 'person') == 'person') for r in db.execute(
                'SELECT d.session,d.messages,s.agent,s.session_id FROM day_sessions d JOIN sessions s ON s.id=d.session WHERE d.day=?', (day,))}
            chosen = [session for session, (_, own) in held.items() if own] or list(held)
            total = sum(held[session][0] for session in chosen)
            for r in db.execute(f'''SELECT m.at,m.session,m.turn,m.role,m.origin,m.preview,s.agent,s.session_id
                    FROM messages m JOIN sessions s ON s.id=m.session WHERE m.day=? AND m.preview<>'' AND m.session IN ({','.join('?' * len(chosen))})
                    ORDER BY m.at,m.session,m.turn LIMIT ? OFFSET ?''', (day, *chosen, limit, offset)):
                now = sessions.get((r['agent'], r['session_id'])) or {}
                items.append({'id': f"{r['session']}-{r['turn']}", 'day': day, 'at': moment(r['at']), 'agent': r['agent'], 'session_id': r['session_id'],
                              'hash': now.get('hash'), 'turn_idx': r['turn'], 'role': r['role'], 'preview': r['preview'], 'title': now.get('title', ''), 'origin': r['origin'] if held[r['session']][1] and not BRIEF.match(r['preview']) else 'agent_task'})
        return {'days': {key: {'messages': n} for key, n in counts.items() if key.startswith(month)}, 'items': items, 'total': total}
    return answer(STORE, ('calendar', month, day, offset, limit), ('calendar', 'conversations') if day else ('calendar',), build)

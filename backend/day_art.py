"""One illustration per day, drawn from what actually happened that day.

Claude Haiku 5.5 reads the day's real activity and writes a short drawing plan;
Claude Sonnet 5.5 turns the plan into a standalone SVG. Calls go through
claude_client: the API key when it has credit, otherwise the signed-in Claude session.
Drawings are sanitized and served as images (scripts in an <img> SVG never run).
"""
import json
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import Response
from . import claude_client
from .claude_client import ClaudeError

router = APIRouter(prefix='/api/day-art')
STORE = None
TZ = ZoneInfo('Europe/Istanbul')
PLANNER = 'claude-haiku-5-5'
ILLUSTRATOR = 'claude-sonnet-5-5'
STATE = {'running': False, 'current': None, 'queue': [], 'last_error': None, 'available': None}
_queue_lock = threading.Lock()
_wake = threading.Event()

MOODS = ('calm, focused, hopeful, energetic, reflective, playful, tired, melancholic, curious, determined, cozy, quiet, warm, '
         'contemplative, rhythmic, persistent, industrious, steady, nostalgic, scattered, productive, busy, restless, serene, joyful, patient')

# There is deliberately no house style, place or recurring motif: each day is read on its own and
# gets its own art direction. The planner sees the latest drawings only so it can move away from them.
PLAN_SYSTEM = (
    'You are the art director of a personal daily calendar. Each day gets one original artwork made from what the '
    'person actually did that day (work sessions with AI agents, projects, decisions, finished tasks, a journal note, mood). '
    'Read this day on its own terms and decide everything from scratch: what the picture is about, the medium and '
    'technique, the composition, the point of view and the palette. Nothing is fixed. There is no house style, no '
    'home city, no recurring setting, no recurring props. Do not set the picture in a real city or landmark unless '
    "the day's own content is about that place. "
    'Find the idea in the specifics of the day (the project, the problem, the decision, the feeling) rather than in '
    'generic scenery. The image may be literal, symbolic, abstract, surreal, diagrammatic, a still life, a character '
    'scene, a pattern, a map, a game, anything that fits. Range widely across art directions, for example: '
    'Japanese woodblock print, Bauhaus or Swiss poster, risograph zine, paper cut-out collage, isometric diorama, '
    'pixel art, ligne claire comic panel, Art Deco, Soviet constructivism, botanical plate, blueprint, stained glass, '
    'Islamic geometric pattern, Memphis design, children\'s picture book, abstract colour-field, op art, '
    'tarot card, scientific diagram, embroidery, mosaic, minimal single-line drawing, 1970s sci-fi paperback cover. '
    'These are examples, not a menu to cycle through; invent your own when it fits better. '
    'You are shown the most recent drawings: the new one must clearly differ from every one of them in art direction, '
    'subject, setting, composition and palette. Never repeat a setting such as a desk, a window view, a waterfront, '
    'a ferry or a table unless the day is genuinely about it. Keep names of private people out. No text in the image. '
    'Answer with JSON only, no prose, using exactly these keys: '
    '{"title": "2-5 word Turkish title", "caption": "one Turkish sentence saying what the picture shows and why it is this day", '
    '"style": "the art direction in a few English words, e.g. \\"risograph zine, two-colour overprint\\"", '
    '"subject": "the main subject in a few English words", '
    '"scene": "detailed English brief for an illustrator: subject, composition, point of view, foreground/background, '
    'light, texture and how the chosen style should look", '
    '"palette": ["#rrggbb", "#rrggbb", "#rrggbb", "#rrggbb", "#rrggbb"], "mood": "one of: ' + MOODS + '"}'
)

DRAW_SYSTEM = (
    'You are a versatile artist who works in pure SVG and can convincingly render any style an art director asks for. '
    'Return exactly one complete <svg> element and nothing else: no markdown fences, no commentary. '
    'Requirements: xmlns="http://www.w3.org/2000/svg", viewBox="0 0 1200 800", no width/height attributes, no <script>, '
    'no event attributes, no <foreignObject>, no <image>, no external references or fonts, no <text>. '
    'Use only shapes, paths, gradients, patterns and filters defined inline. Keep it under 60 KB. '
    'Fill the whole canvas. Follow the given art direction faithfully, including its characteristic shapes, line, '
    'texture and colour handling, instead of falling back to a generic flat illustration. No letters, numbers, logos '
    'or UI screenshots; never draw code or chat bubbles.'
)

# Words that, in the old prompts, became a default setting for almost every day.
STOCK_SETTINGS = ('istanbul', 'bosphorus', 'ferry', 'minaret', 'galata', 'golden horn', 'tulip-shaped tea', 'simit')


def setup(store):
    global STORE
    STORE = store
    with store.lock:
        store.db.execute('''CREATE TABLE IF NOT EXISTS day_art(
            day TEXT PRIMARY KEY, revision INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'empty',
            title TEXT DEFAULT '', caption TEXT DEFAULT '', plan TEXT DEFAULT '', svg TEXT DEFAULT '',
            error TEXT DEFAULT '', models TEXT DEFAULT '', cost REAL DEFAULT 0, created TEXT, updated TEXT)''')
        # Jobs interrupted by a restart are retried rather than left "drawing" forever.
        store.db.execute("UPDATE day_art SET status=CASE WHEN svg<>'' THEN 'ready' ELSE 'empty' END WHERE status IN ('queued','planning','drawing')")
        store.db.commit()
    STATE['available'] = bool(claude_client.routes())
    threading.Thread(target=worker, name='day-art', daemon=True).start()


# ---- Claude ---------------------------------------------------------------------
def run_claude(prompt, system, model, effort='medium', timeout=600):
    return claude_client.ask(prompt, system, model, effort=effort, timeout=timeout, max_tokens=48000)


# ---- Day context ----------------------------------------------------------------
def recent_drawings(day, limit=12):
    """The latest finished plans other than this day, newest first, so the planner can steer away from them."""
    rows = STORE.reader().execute("SELECT day,title,plan FROM day_art WHERE svg<>'' AND day<>? ORDER BY updated DESC LIMIT ?",
                                  (day, limit)).fetchall()
    result = []
    for r in rows:
        plan = json.loads(r['plan']) if r['plan'] else {}
        result.append({'day': r['day'], 'title': r['title'], 'style': plan.get('style') or 'flat editorial illustration',
                       'subject': plan.get('subject') or (plan.get('scene') or '')[:140], 'palette': plan.get('palette', [])})
    return result


def _words(text):
    return {w for w in re.findall(r'[a-z]{4,}', (text or '').lower())}


def repetition(plan, recent, context):
    """Why a plan repeats earlier drawings, or '' when it is fresh enough."""
    scene = (plan.get('scene', '') + ' ' + plan.get('subject', '')).lower()
    stock = [w for w in STOCK_SETTINGS if w in scene and w not in context.lower()]
    if stock:
        return 'It falls back on a stock setting the day does not mention: ' + ', '.join(stock) + '.'
    style = _words(plan.get('style'))
    for item in recent[:6]:
        other = _words(item['style'])
        if style and other and len(style & other) / len(style | other) >= 0.5:
            return f'Its art direction "{plan.get("style")}" is too close to the drawing of {item["day"]} ("{item["style"]}").'
    return ''


def day_context(day):
    from .day_summary import day_summary
    summary = day_summary(day)
    selected = date.fromisoformat(day)
    lines = [f'Tarih: {day} ({["Pazartesi","Salı","Çarşamba","Perşembe","Cuma","Cumartesi","Pazar"][selected.weekday()]}).',
             f'Toplam mesaj: {summary.get("messages_total", 0)}.']
    work = summary.get('work', {}).get('items', [])
    if work:
        lines.append('Çalışma oturumları:')
        lines += [f'- {w.get("title")} (proje: {w.get("project") or "—"}, ajan: {w.get("agent")}, {w.get("messages")} mesaj)' for w in work]
    decisions = summary.get('decisions', {}).get('items', [])
    if decisions:
        lines.append('Alınan kararlar: ' + '; '.join(d['title'] for d in decisions))
    done = summary.get('tasks', {}).get('completed', {}).get('items', [])
    if done:
        lines.append('Biten işler: ' + '; '.join(t['title'] for t in done))
    for j in summary.get('journal', {}).get('items', [])[:1]:
        if j.get('mood'):
            lines.append(f'Ruh hâli: {j["mood"]}')
        if j.get('body'):
            lines.append('Günlük notu: ' + j['body'][:700])
    activity = bool(work or decisions or done or summary.get('journal', {}).get('items'))
    return '\n'.join(lines), activity


# ---- SVG safety -----------------------------------------------------------------
def sanitize(svg):
    match = re.search(r'<svg\b[\s\S]*</svg>', svg)
    if not match:
        raise ClaudeError('Çizim geçerli bir SVG değildi.')
    svg = match.group(0)
    svg = re.sub(r'<(script|foreignObject|iframe|object|embed|image|text|style)\b[\s\S]*?(</\1>|/>)', '', svg, flags=re.I)
    svg = re.sub(r'\son[a-z]+\s*=\s*("[^"]*"|\'[^\']*\')', '', svg, flags=re.I)
    svg = re.sub(r'\s(?:xlink:)?href\s*=\s*("(?!#)[^"]*"|\'(?!#)[^\']*\')', '', svg, flags=re.I)
    svg = re.sub(r'url\(\s*["\']?(?!#)[^)]*\)', 'none', svg, flags=re.I)
    if 'viewBox' not in svg[:400]:
        svg = svg.replace('<svg', '<svg viewBox="0 0 1200 800"', 1)
    if 'xmlns=' not in svg[:400]:
        svg = svg.replace('<svg', '<svg xmlns="http://www.w3.org/2000/svg"', 1)
    if len(svg) > 400_000:
        raise ClaudeError('Çizim çok büyük çıktı.')
    return svg


def parse_plan(text):
    match = re.search(r'\{[\s\S]*\}', text)
    if not match:
        raise ClaudeError('Çizim planı okunamadı.')
    plan = json.loads(match.group(0))
    for key in ('title', 'caption', 'scene'):
        if not isinstance(plan.get(key), str) or not plan[key].strip():
            raise ClaudeError('Çizim planı eksik.')
    palette = [c for c in plan.get('palette', []) if isinstance(c, str) and re.fullmatch(r'#[0-9a-fA-F]{6}', c)]
    plan['palette'] = palette[:6]
    return plan


# ---- Storage --------------------------------------------------------------------
def now():
    return datetime.now(timezone.utc).isoformat()


def row(day):
    # Reads use the per-thread reader, so images and status never wait behind a scan or a drawing.
    r = STORE.reader().execute('SELECT * FROM day_art WHERE day=?', (day,)).fetchone()
    return dict(r) if r else None


def set_status(day, status, **fields):
    with STORE.lock:
        current = STORE.db.execute('SELECT revision FROM day_art WHERE day=?', (day,)).fetchone()
        stamp = now()
        if current is None:
            STORE.db.execute('INSERT INTO day_art(day,status,created,updated) VALUES(?,?,?,?)', (day, status, stamp, stamp))
        cols = ', '.join(f'{k}=?' for k in fields)
        STORE.db.execute(f'UPDATE day_art SET status=?, updated=?{", " + cols if cols else ""} WHERE day=?', (status, stamp, *fields.values(), day))
        STORE.db.commit()
    STORE.revision += 1


def generate(day):
    """Plan with Haiku, draw with Sonnet. Errors are stored, never raised to the worker."""
    STATE['current'] = day
    try:
        context, _ = day_context(day)
        set_status(day, 'planning', error='')
        recent = recent_drawings(day)
        brief = context
        if recent:
            brief += '\n\nRecent drawings (the new one must differ from all of them):\n' + '\n'.join(
                f'- {r["day"]} "{r["title"]}": {r["style"]}; {r["subject"]}; palette {" ".join(r["palette"][:5])}' for r in recent)
        plan_text, plan_cost = run_claude(brief, PLAN_SYSTEM, PLANNER, timeout=180)
        plan = parse_plan(plan_text)
        problem = repetition(plan, recent, context)
        if problem:
            # One second attempt with the reason spelled out; a still-similar answer is accepted rather than looping.
            retry = brief + f'\n\nYour previous plan was rejected. {problem} Choose a different direction.'
            plan_text, retry_cost = run_claude(retry, PLAN_SYSTEM, PLANNER, timeout=180)
            plan, plan_cost = parse_plan(plan_text), plan_cost + retry_cost
        set_status(day, 'drawing', title=plan['title'][:80], caption=plan['caption'][:300], plan=json.dumps(plan, ensure_ascii=False))
        prompt = (f'Day: {day}\nTitle (do not write it): {plan["title"]}\n'
                  f'Art direction: {plan.get("style") or "your own choice, anything but a generic flat illustration"}\n'
                  f'Brief: {plan["scene"]}\n'
                  f'Mood: {plan.get("mood", "")}\nPalette: {", ".join(plan["palette"]) or "choose a distinctive palette that suits the style"}\n'
                  'Draw it now.')
        svg_text, draw_cost = run_claude(prompt, DRAW_SYSTEM, ILLUSTRATOR, effort='medium', timeout=900)
        svg = sanitize(svg_text)
        with STORE.lock:
            STORE.db.execute('UPDATE day_art SET revision=revision+1 WHERE day=?', (day,))
            STORE.db.commit()
        set_status(day, 'ready', svg=svg, models=f'{PLANNER} → {ILLUSTRATOR}', cost=round(plan_cost + draw_cost, 4), error='')
        STORE.event('day_art_ready', {'day': day, 'title': plan['title']})
        STATE['last_error'] = None
    except Exception as error:  # noqa: BLE001 - the worker must survive any single failure
        message = str(error)[:300] or type(error).__name__
        existing = row(day)
        set_status(day, 'ready' if existing and existing.get('svg') else 'failed', error=message)
        STATE['last_error'] = message
    finally:
        STATE['current'] = None


def enqueue(day, front=False):
    with _queue_lock:
        if day in STATE['queue'] or STATE['current'] == day:
            return False
        STATE['queue'].insert(0, day) if front else STATE['queue'].append(day)
    existing = row(day)
    set_status(day, 'queued', **({} if existing else {}))
    _wake.set()
    return True


# ---- Automation -----------------------------------------------------------------
def settings():
    path = STORE.base / 'day-art-settings.json'
    try:
        return {'auto': True, 'backfill_started': False, **json.loads(path.read_text(encoding='utf-8'))}
    except (OSError, ValueError):
        return {'auto': True, 'backfill_started': False}


def save_settings(values):
    path = STORE.base / 'day-art-settings.json'
    path.write_text(json.dumps(values, ensure_ascii=False), encoding='utf-8')


_active_cache = {'key': None, 'days': []}
_signature = {'token': None, 'value': None}


def activity_signature():
    """Changes only when messages, notes or conversation projects change; cheap enough to ask on every request.

    SQLite's data_version moves on any commit by another connection (drawing progress too), so it is only
    a fast path: when it moves, the real content is fingerprinted before any cache is thrown away.
    """
    calendar = STORE.base / 'calendar.sqlite'
    mtime = calendar.stat().st_mtime_ns if calendar.exists() else 0
    db = STORE.reader()
    token = (id(db), db.execute('PRAGMA data_version').fetchone()[0])
    if _signature['token'] != token:
        notes = tuple(db.execute("SELECT count(*), total(json_extract(data,'$.revision')) FROM notes").fetchone())
        conversations = tuple(db.execute('SELECT count(*), max(updated) FROM conversations').fetchone())
        _signature.update(token=token, value=(notes, conversations))
    return (mtime, _signature['value'])


def active_days():
    """Every day that holds something of the person: messages, a journal note or finished work."""
    calendar = STORE.base / 'calendar.sqlite'
    key = activity_signature()
    if _active_cache['key'] == key:
        return list(_active_cache['days'])
    days = set()
    if calendar.exists():
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect(calendar.resolve().as_uri() + '?mode=ro', uri=True, timeout=10)) as db:
            days.update(r[0] for r in db.execute('SELECT DISTINCT day FROM messages'))
    for n in STORE.summary_notes(reader=True):
        props = n.get('properties') or {}
        if n.get('entity_type') == 'journal' and props.get('day'):
            days.add(props['day'])
    result = sorted((d for d in days if d), reverse=True)
    _active_cache.update(key=key, days=result)
    return list(result)


def backfill_allowed():
    """The first batch of drawings waits for the user's API key; after that the normal key-then-session chain applies."""
    config = settings()
    if config.get('backfill_started'):
        return True
    if claude_client.api_key():
        save_settings({**config, 'backfill_started': True})
        return True
    return False


def due_days():
    """Days that need a drawing, newest first. Only days with activity are drawn, never empty ones.

    A day is drawn once it is over: at midnight yesterday goes to the front of the line.
    Past days: never drawn, failed more than six hours ago, or drawn while the day was
    still under way (by hand, before midnight), so the picture missed the rest of the day.
    Today is never drawn automatically; the "draw now" button still works.
    """
    config = settings()
    if not config.get('auto'):
        return []
    clock = datetime.now(TZ)
    today = clock.date().isoformat()
    yesterday = (clock.date() - timedelta(days=1)).isoformat()
    have = {r['day']: (r['status'], r['updated'], r['plan'], r['error'])
            for r in STORE.reader().execute('SELECT day,status,updated,plan,error FROM day_art')}

    def stamp_of(updated):
        return datetime.fromisoformat(updated).astimezone(TZ) if updated else None

    def needs(key):
        status, updated, _, _ = have.get(key, ('empty', None, '', ''))
        if status == 'empty':
            return True
        stamp = stamp_of(updated)
        if status == 'failed':
            return not stamp or clock - stamp > timedelta(hours=6)
        return status == 'ready' and bool(stamp) and stamp.date().isoformat() <= key

    def old_style(key):
        # Drawings from the old house-style prompt carry no art direction; the user asked for all of them
        # to be redrawn. A failed redraw keeps its old picture and is retried after six hours, not in a loop.
        status, updated, plan, error = have.get(key, ('empty', None, '', ''))
        if status != 'ready' or not plan or '"style"' in plan:
            return False
        stamp = stamp_of(updated)
        return not error or not stamp or clock - stamp > timedelta(hours=6)

    lived = [d for d in active_days() if d < today]
    active = [d for d in lived if needs(d)]
    days = [d for d in active if d == yesterday]
    if backfill_allowed():
        days += [d for d in active if d != yesterday]
        # Redraws run from the first day forward, after anything that has no picture at all.
        days += sorted(d for d in lived if d not in days and old_style(d))
    return days


def seconds_to_midnight():
    clock = datetime.now(TZ)
    tomorrow = datetime.combine(clock.date() + timedelta(days=1), datetime.min.time(), TZ)
    return max(1.0, (tomorrow - clock).total_seconds())


def coverage():
    active = active_days()
    drawn = {r[0] for r in STORE.reader().execute("SELECT day FROM day_art WHERE svg<>''")}
    return {'active_days': len(active), 'drawn': len([d for d in active if d in drawn]), 'first_day': active[-1] if active else None,
            'waiting_for_key': not settings().get('backfill_started') and not claude_client.api_key()}


def worker():
    while True:
        try:
            with _queue_lock:
                day = STATE['queue'].pop(0) if STATE['queue'] else None
            STATE['available'] = bool(claude_client.routes())
            if day is None and STATE['available']:
                due = due_days()
                day = due[0] if due else None
            if day:
                STATE['running'] = True
                generate(day)
                STATE['running'] = False
                # Leave the Claude session room for the user's own work between automatic drawings;
                # the API key route has no such contention, so it only takes a short breath.
                pause = 5 if STATE['queue'] else 20 if claude_client.STATE.get('last_route') == 'api' else 120
                _wake.wait(pause)
                _wake.clear()
                continue
        except Exception as error:  # noqa: BLE001
            STATE['last_error'] = str(error)[:300]
            STATE['running'] = False
        # Wake right after midnight so the finished day is drawn at once.
        _wake.wait(min(600, seconds_to_midnight() + 5))
        _wake.clear()


# ---- API ------------------------------------------------------------------------
def valid_day(day):
    try:
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', day):
            raise ValueError
        if date.fromisoformat(day) > datetime.now(TZ).date():
            raise HTTPException(422, 'Gelecek günler çizilemez.')
    except ValueError:
        raise HTTPException(400, 'Gün YYYY-AA-GG olmalı.')
    return day


def public(r):
    if not r:
        return None
    plan = json.loads(r['plan']) if r.get('plan') else {}
    return {'day': r['day'], 'status': r['status'], 'revision': r['revision'], 'title': r['title'], 'caption': r['caption'],
            'palette': plan.get('palette', []), 'mood': plan.get('mood'), 'has_image': bool(r['svg']), 'error': r['error'],
            'models': r['models'], 'updated': r['updated'], 'url': f'/api/day-art/{r["day"]}.svg?v={r["revision"]}' if r['svg'] else None}


@router.get('')
def month(month: str):
    if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', month):
        raise HTTPException(400, 'Ay YYYY-AA olmalı.')
    rows = [dict(r) for r in STORE.reader().execute("SELECT day,status,revision,title,caption,plan,error,models,updated,svg<>'' as svg FROM day_art WHERE day BETWEEN ? AND ?", (month + '-01', month + '-31'))]
    for r in rows:
        r['svg'] = 'x' if r['svg'] else ''
    return {'items': [public(r) for r in rows], 'status': status()}


@router.get('/status')
def status():
    return {'available': STATE['available'], 'running': STATE['running'], 'current': STATE['current'], 'queue': list(STATE['queue']),
            'last_error': STATE['last_error'], 'auto': settings().get('auto'), 'planner': PLANNER, 'illustrator': ILLUSTRATOR,
            'claude': claude_client.status(), 'coverage': coverage()}


@router.post('/settings')
def update_settings(data: dict = Body(...)):
    current = settings()
    if 'auto' in data:
        current['auto'] = bool(data['auto'])
    save_settings(current)
    _wake.set()
    return status()


@router.get('/{day}.svg')
def image(day: str):
    r = row(valid_day(day))
    if not r or not r['svg']:
        raise HTTPException(404, 'Bu gün için çizim yok.')
    return Response(r['svg'], media_type='image/svg+xml', headers={'Cache-Control': 'private, max-age=31536000, immutable',
                                                                  'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'"})


@router.get('/{day}')
def get_day(day: str):
    return {'art': public(row(valid_day(day))), 'status': status()}


@router.post('/{day}/generate')
def request_drawing(day: str):
    valid_day(day)
    STATE['available'] = bool(claude_client.routes())
    if not STATE['available']:
        raise HTTPException(503, 'Claude ulaşılamıyor: API anahtarı yok ve Claude Code bulunamadı. Claude masaüstü uygulamasında oturum aç.')
    enqueue(day, front=True)
    return {'art': public(row(day)), 'status': status()}

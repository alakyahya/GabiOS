"""One moving illustration per day, drawn from what actually happened that day.

Claude Opus 5.6 reads the day's real activity and writes a short drawing plan, then turns the plan
into a standalone SVG that moves like a GIF (SMIL animation, so it stays sharp and small). Calls go through
claude_client: the API key when it has credit, otherwise the signed-in Claude session.
Drawings are sanitized and served as images (scripts in an <img> SVG never run).
"""
import gzip
import json
import re
import statistics
import threading
import xml.etree.ElementTree as ElementTree
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Body, HTTPException, Query
from fastapi.responses import Response
from . import art_batch, art_film, claude_client
from .calendar_index import message_days
from .claude_client import ClaudeError
from .core import ISTANBUL as TZ
from .readcache import answer, remember

router = APIRouter(prefix='/api/day-art')
STORE = None
MODEL = claude_client.MODEL
STATE = {'running': False, 'current': None, 'queue': [], 'last_error': None, 'available': None, 'failures': 0}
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
    '"motion": "what moves in the picture and how, in one or two English sentences, telling the same story as the '
    'scene in a manner that suits the style. A seamless loop is lovely when it comes naturally, but never force one: a small '
    'moment that plays out and starts over, or plays once and rests, is just as good", '
    '"palette": ["#rrggbb", "#rrggbb", "#rrggbb", "#rrggbb", "#rrggbb"], "mood": "one of: ' + MOODS + '"}'
)

# Added when one request plans several days (the bulk redraw).
SEVERAL_DAYS = (
    ' This request holds several days, each under its own date. Answer with one JSON array that has one such object per day, in the '
    'given order, each with the additional key "day" ("YYYY-MM-DD"). Read every day separately and on its own terms; the drawings of '
    'this request must differ from each other as clearly as from the earlier ones.'
)

DRAW_SYSTEM = (
    'You are a versatile artist who works in pure SVG and can convincingly render any style an art director asks for. '
    'Return exactly one complete <svg> element and nothing else: no markdown fences, no commentary. '
    'Requirements: xmlns="http://www.w3.org/2000/svg", viewBox="0 0 1200 800", no width/height attributes, no <script>, '
    'no event attributes, no <foreignObject>, no <image>, no external references or fonts, no <text>. '
    'Use only shapes, paths, gradients, patterns and filters defined inline. Aim for a rich, finished picture of 15 to 45 KB. '
    'The picture moves like a well-made GIF: animate it with SMIL only (<animate>, <animateTransform>, <animateMotion>), no <style> and no CSS. '
    'Follow the motion in the brief. When it suits the scene, let the picture loop: choose one loop of 6, 8 or 10 seconds for the whole picture, '
    'give every repeating animation (repeatCount="indefinite") a dur that divides that loop evenly (in an 8 second loop: 8s, 4s or 2s), and let each '
    'end where it began, so the loop has no seam. Do not force a loop: when the moment is better told once, use no repeatCount anywhere, finish '
    'within 8 seconds and hold the last frame (fill="freeze"). '
    'Give the main subject a clear, meaningful movement and let two to six smaller details move quietly; keep the rest still. '
    'Never flash, flicker or shake. Animate transform, opacity, positions, path data of equal structure or stroke-dashoffset; never animate '
    'a filter or anything under a filter, since that is slow to paint. '
    'To move an element that already has a transform, wrap it in a <g> and animate the group. '
    'With every animation removed, the same file must still be a complete, well-composed picture. '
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
        store.watch('day_art')
    claude_client.on_change = lambda: store.changed('drawing')
    STATE['available'] = bool(claude_client.routes())
    threading.Thread(target=worker, name='day-art', daemon=True).start()


def tell(**changes):
    """What the drawing worker is doing; open pages hear about it."""
    if any(STATE.get(key) != value for key, value in changes.items()):
        STATE.update(changes)
        STORE.changed('drawing')


# ---- Claude ---------------------------------------------------------------------
def run_claude(prompt, system, model, effort='medium', timeout=600):
    return claude_client.ask(prompt, system, model, effort=effort, timeout=timeout, max_tokens=48000)


# ---- Day context ----------------------------------------------------------------
def _style_of(day, title, plan):
    return {'day': day, 'title': title, 'style': plan.get('style') or 'flat editorial illustration',
            'subject': plan.get('subject') or (plan.get('scene') or '')[:140], 'palette': plan.get('palette', [])}


def recent_drawings(day, limit=12):
    """The latest finished plans other than this day, newest first, so the planner can steer away from them."""
    rows = STORE.reader().execute("SELECT day,title,plan FROM day_art WHERE svg<>'' AND day<>? ORDER BY updated DESC LIMIT ?",
                                  (day, limit)).fetchall()
    return [_style_of(r['day'], r['title'], json.loads(r['plan']) if r['plan'] else {}) for r in rows]


def _list_of(recent):
    return '\n'.join(f'- {r["day"]} "{r["title"]}": {r["style"]}; {r["subject"]}; palette {" ".join(r["palette"][:5])}' for r in recent)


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
    if not activity:
        # Some old days were drawn from records that no longer exist; the first drawing's own words are what is left of them.
        old = row(day)
        if old and old['svg']:
            lines.append(f'Bu günün kayıtları artık yok. O gün için yapılmış ilk çizimin adı: {old["title"]}. Açıklaması: {old["caption"]}')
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
    # An animation may not write a link that the rule above has just removed.
    svg = re.sub(r'<(animate\w*|set)\b[^>]*attributeName\s*=\s*["\'](?:xlink:)?href["\'][^>]*?(/>|>[\s\S]*?</\1>)', '', svg, flags=re.I)
    if len(svg) > 400_000:
        raise ClaudeError('Çizim çok büyük çıktı.')
    try:
        # A browser shows nothing at all for a malformed SVG image, so it must never replace a good one.
        ElementTree.fromstring(svg)
    except ElementTree.ParseError as error:
        raise ClaudeError(f'Çizim bozuk bir SVG çıktı: {error}')
    return svg


def still(svg):
    """The same drawing without its animations: calendar pages show dozens at once, and some people prefer no motion."""
    svg = re.sub(r'<(animate\w*|set)\b[^>]*/>', '', svg)
    return re.sub(r'<(animate\w*|set)\b[^>]*>[\s\S]*?</\1>', '', svg)


def parse_plan(text):
    match = re.search(r'\{[\s\S]*\}', text)
    if not match:
        raise ClaudeError('Çizim planı okunamadı.')
    return check_plan(json.loads(match.group(0)))


def check_plan(plan):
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


def draw_prompt(day, plan):
    return (f'Day: {day}\nTitle (do not write it): {plan["title"]}\n'
            f'Art direction: {plan.get("style") or "your own choice, anything but a generic flat illustration"}\n'
            f'Brief: {plan["scene"]}\n'
            f'Motion: {plan.get("motion") or "your choice: a short movement that brings the main subject to life"}\n'
            f'Mood: {plan.get("mood", "")}\nPalette: {", ".join(plan["palette"]) or "choose a distinctive palette that suits the style"}\n'
            'Draw it now.')


def plan_days(days, planned=()):
    """One plan per day, all in one request. `planned` are plans still waiting for their drawing. Returns ({day: plan}, cost)."""
    contexts = {day: day_context(day)[0] for day in days}
    recent = [_style_of(d, p['title'], p) for d, p in planned] + [r for r in recent_drawings('', 40) if r['day'] not in days]
    plans, cost, notes = {}, 0.0, ''
    for _ in range(2):  # one second attempt, only for the days whose plan repeats another
        todo = [d for d in days if d not in plans]
        seen = [_style_of(d, p['title'], p) for d, p in plans.items()] + recent
        brief = '\n\n'.join(f'=== {d} ===\n{contexts[d]}' for d in todo)
        if seen:
            brief += '\n\nEarlier drawings (every new one must differ from all of them):\n' + _list_of(seen[:40])
        text, spent = run_claude(brief + notes, PLAN_SYSTEM + SEVERAL_DAYS, MODEL, timeout=600)
        cost += spent
        match = re.search(r'\[[\s\S]*\]', text)
        rejected = {}
        for item in json.loads(match.group(0)) if match else []:
            if not isinstance(item, dict) or item.get('day') not in todo:
                continue
            try:
                plan = check_plan(item)
            except ClaudeError:
                continue
            problem = repetition(plan, [_style_of(d, p['title'], p) for d, p in plans.items()][::-1] + recent, contexts[item['day']])
            if problem and not notes:
                rejected[item['day']] = problem
            else:
                plans[item['day']] = plan
        if not rejected:
            break
        notes = '\n\nYour previous plans for these days were rejected:\n' + '\n'.join(f'- {d}: {why}' for d, why in rejected.items()) + '\nChoose different directions.'
    if not plans:
        raise ClaudeError('Çizim planları okunamadı.')
    return plans, cost


def keep_drawing(day, plan, svg_text, cost):
    """The finished picture, its words and its colours replace the old ones together."""
    svg = sanitize(svg_text)
    set_status(day, 'ready', svg=svg, title=plan['title'][:80], caption=plan['caption'][:300], plan=json.dumps(plan, ensure_ascii=False),
               models=MODEL, cost=round(cost, 4), error='')
    with STORE.lock:
        STORE.db.execute('UPDATE day_art SET revision=revision+1 WHERE day=?', (day,))
        STORE.db.commit()
    STORE.event('day_art_ready', {'day': day, 'title': plan['title']})
    art_film.wake()


def keep_failure(day, error):
    """An earlier picture stays when a new one fails."""
    message = str(error)[:300] or type(error).__name__
    existing = row(day)
    set_status(day, 'ready' if existing and existing.get('svg') else 'failed', error=message)
    return message


def generate(day):
    """Plan, then draw. Errors are stored, never raised to the worker."""
    tell(current=day)
    try:
        context, _ = day_context(day)
        set_status(day, 'planning', error='')
        recent = recent_drawings(day)
        brief = context
        if recent:
            brief += '\n\nRecent drawings (the new one must differ from all of them):\n' + _list_of(recent)
        plan_text, plan_cost = run_claude(brief, PLAN_SYSTEM, MODEL, timeout=300)
        plan = parse_plan(plan_text)
        problem = repetition(plan, recent, context)
        if problem:
            # One second attempt with the reason spelled out; a still-similar answer is accepted rather than looping.
            retry = brief + f'\n\nYour previous plan was rejected. {problem} Choose a different direction.'
            plan_text, retry_cost = run_claude(retry, PLAN_SYSTEM, MODEL, timeout=300)
            plan, plan_cost = parse_plan(plan_text), plan_cost + retry_cost
        set_status(day, 'drawing')
        svg_text, draw_cost = run_claude(draw_prompt(day, plan), DRAW_SYSTEM, MODEL, timeout=1200)
        keep_drawing(day, plan, svg_text, plan_cost + draw_cost)
        tell(last_error=None, failures=0)
    except Exception as error:  # noqa: BLE001 - the worker must survive any single failure
        tell(last_error=keep_failure(day, error), failures=STATE['failures'] + 1)
    finally:
        tell(current=None)


def enqueue(day, front=False):
    with _queue_lock:
        if day in STATE['queue'] or STATE['current'] == day:
            return False
        STATE['queue'].insert(0, day) if front else STATE['queue'].append(day)
    set_status(day, 'queued')
    STORE.changed('drawing')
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
    STORE.changed('drawing')


def active_days():
    """Every day that holds something of the person, newest first: messages or a journal note."""
    def build():
        days = set(message_days(STORE))
        days.update((n.get('properties') or {}).get('day') for n in STORE.records() if n.get('entity_type') == 'journal')
        return sorted((d for d in days if d), reverse=True)
    return list(remember(STORE, 'active-days', ('calendar', 'notes'), build))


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
    have = {r['day']: (r['status'], r['updated']) for r in STORE.reader().execute('SELECT day,status,updated FROM day_art')}

    def needs(key):
        status, updated = have.get(key, ('empty', None))
        if status == 'empty':
            return True
        stamp = datetime.fromisoformat(updated).astimezone(TZ) if updated else None
        if status == 'failed':
            return not stamp or clock - stamp > timedelta(hours=6)
        return status == 'ready' and bool(stamp) and stamp.date().isoformat() <= key

    active = [d for d in active_days() if d < today and needs(d)]
    days = [d for d in active if d == yesterday]
    if backfill_allowed():
        days += [d for d in active if d != yesterday]
        if config.get('redraw') and not claude_client.api_key():
            # Without an API key there are no batches: the signed-in session redraws one picture after another.
            days += [d for d in outdated_days() if d not in days]
    return days


def outdated_days():
    """Days whose picture was made by an earlier model, newest first. A failed redraw keeps its old picture and rests for six hours."""
    limit = (datetime.now(timezone.utc) - timedelta(hours=6)).isoformat()
    return [r[0] for r in STORE.reader().execute(
        "SELECT day FROM day_art WHERE svg<>'' AND models<>? AND day<? AND (error='' OR updated<?) ORDER BY day DESC",
        (MODEL, datetime.now(TZ).date().isoformat(), limit))]


def seconds_to_midnight():
    clock = datetime.now(TZ)
    tomorrow = datetime.combine(clock.date() + timedelta(days=1), datetime.min.time(), TZ)
    return max(1.0, (tomorrow - clock).total_seconds())


def coverage():
    active = active_days()
    drawn = {r[0] for r in STORE.reader().execute("SELECT day FROM day_art WHERE svg<>''")}
    return {'active_days': len(active), 'drawn': len([d for d in active if d in drawn]), 'first_day': active[-1] if active else None,
            'waiting_for_key': not settings().get('backfill_started') and not claude_client.api_key()}


def redraw_state():
    counts = {bool(r[0]): (r[1], r[2] or 0.0) for r in STORE.reader().execute(
        "SELECT models=?,COUNT(*),SUM(cost) FROM day_art WHERE svg<>'' GROUP BY 1", (MODEL,))}
    (done, spent), (remaining, _) = counts.get(True, (0, 0.0)), counts.get(False, (0, 0.0))
    # What the latest ones cost says what the rest will; a drawing sent on its own costs about twice as much as one in a batch.
    latest = [r[0] for r in STORE.reader().execute("SELECT cost FROM day_art WHERE svg<>'' AND models=? AND cost>0 ORDER BY updated DESC LIMIT 15", (MODEL,))]
    each = statistics.median(latest) if len(latest) > 3 else 0.35 if claude_client.batches_usable() else 0.72
    return {'active': bool(settings().get('redraw')), 'remaining': remaining, 'done': done, 'under_way': len(art_batch.days_under_way(STORE)),
            'spent_usd': round(spent, 2), 'estimate_usd': round(remaining * each, 1)}


def start_redraw(limit=None):
    """Redraw every picture made by an earlier model, or only the newest `limit` of them. The old ones are kept in a file first."""
    rows = [dict(r) for r in STORE.reader().execute("SELECT * FROM day_art WHERE svg<>'' AND models<>?", (MODEL,))]
    if rows and not settings().get('redraw_backup'):
        path = STORE.base / f'day-art-before-{datetime.now(TZ):%Y%m%d-%H%M%S}.json.gz'
        with gzip.open(path, 'wt', encoding='utf-8') as f:
            json.dump(rows, f, ensure_ascii=False)
        save_settings({**settings(), 'redraw_backup': path.name})
    save_settings({**settings(), 'redraw': True, 'redraw_limit': limit, 'backfill_started': True})


def worker():
    while True:
        pause = 600
        try:
            with _queue_lock:
                day = STATE['queue'].pop(0) if STATE['queue'] else None
            tell(available=bool(claude_client.routes()))
            if day is None and STATE['available']:
                due = due_days()
                day = due[0] if due else None
            if day:
                tell(running=True)
                generate(day)
                tell(running=False)
                # Leave the Claude session room for the user's own work between automatic drawings;
                # the API key route has no such contention, so it only takes a short breath.
                # Repeated failures usually mean a usage limit: wait it out instead of failing every remaining day.
                pause = 5 if STATE['queue'] else 1800 if STATE['failures'] >= 3 else 20 if claude_client.STATE.get('last_route') == 'api' else 120
            else:
                pause = art_batch.step() or 600
        except Exception as error:  # noqa: BLE001
            tell(last_error=str(error)[:300], running=False)
        # Wake right after midnight so the finished day is drawn at once.
        _wake.wait(min(pause, seconds_to_midnight() + 5))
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
            'palette': plan.get('palette', []), 'mood': plan.get('mood'), 'has_image': bool(r['svg']), 'animated': '<animate' in (r['svg'] or ''), 'error': r['error'],
            'models': r['models'], 'updated': r['updated'], 'url': f'/api/day-art/{r["day"]}.svg?v={r["revision"]}' if r['svg'] else None,
            **art_film.addresses(r['day'], r['revision'])}


@router.get('')
def month_answer(month: str):
    if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', month):
        raise HTTPException(400, 'Ay YYYY-AA olmalı.')
    return answer(STORE, ('day-art-month', month), ('day_art', 'films'), lambda: drawings(month))


def drawings(month):
    rows = [dict(r) for r in STORE.reader().execute("SELECT day,status,revision,title,caption,plan,error,models,updated,CASE WHEN svg='' THEN '' WHEN instr(svg,'<animate')>0 THEN '<animate' ELSE 'x' END AS svg FROM day_art WHERE day BETWEEN ? AND ?", (month + '-01', month + '-31'))]
    return {'items': [public(r) for r in rows]}


@router.get('/status')
def status_answer():
    return answer(STORE, 'day-art-status', ('day_art', 'drawing', 'calendar', 'notes', '@day'), status)


def status():
    return {'available': STATE['available'], 'running': STATE['running'], 'current': STATE['current'], 'queue': list(STATE['queue']),
            'last_error': STATE['last_error'], 'auto': settings().get('auto'), 'model': MODEL, 'redraw': redraw_state(),
            'coverage': coverage()}


@router.post('/settings')
def update_settings(data: dict = Body(...)):
    current = settings()
    if 'auto' in data:
        current['auto'] = bool(data['auto'])
    save_settings(current)
    _wake.set()
    return status()


@router.post('/redraw')
def redraw_all(data: dict = Body(...)):
    if data.get('start') is True:
        limit = data.get('limit')
        if limit is not None and (isinstance(limit, bool) or not isinstance(limit, int) or limit < 1):
            raise HTTPException(422, 'limit bir gün sayısı olmalı.')
        start_redraw(limit)
    elif data.get('start') is False:
        save_settings({**settings(), 'redraw': False})
    else:
        raise HTTPException(422, 'start true ya da false olmalı.')
    tell(failures=0)
    _wake.set()
    return status()


@router.get('/{day}.svg')
def image(day: str, still_only: bool = Query(False, alias='still')):
    r = row(valid_day(day))
    if not r or not r['svg']:
        raise HTTPException(404, 'Bu gün için çizim yok.')
    return Response(still(r['svg']) if still_only else r['svg'], media_type='image/svg+xml', headers={'Cache-Control': 'private, max-age=31536000, immutable',
                                                                  'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'"})


@router.get('/{day}')
def day_answer(day: str):
    valid_day(day)
    return answer(STORE, ('day-art', day), ('day_art', 'films', 'drawing'), lambda: get_day(day))


def get_day(day):
    """The day's drawing. Until it has one, the last drawing before it comes along for the page to show."""
    art = public(row(day))
    before = None if art and art['url'] else STORE.reader().execute("SELECT * FROM day_art WHERE svg<>'' AND day<? ORDER BY day DESC LIMIT 1", (day,)).fetchone()
    return {'art': art, 'last': public(dict(before)) if before else None, 'status': {'available': STATE['available']}}


@router.post('/{day}/generate')
def request_drawing(day: str):
    valid_day(day)
    tell(available=bool(claude_client.routes()))
    if not STATE['available']:
        raise HTTPException(503, 'Claude ulaşılamıyor: API anahtarı yok ve Claude Code bulunamadı. Claude masaüstü uygulamasında oturum aç.')
    enqueue(day, front=True)
    return get_day(day)

"""Finds the person's projects by reading their conversations.

Claude gets the list of projects as it stands and the next conversations the person held, a few dozen at a time and in order of
time, and says which project each one belongs to, which ones are new and which have a new name. A folder is a hint to it and no
more. links.py then places everything else (what agents and scripts wrote) by what was found, without Claude.
"""
import json
import re
import threading
import time
from collections import Counter, defaultdict
from datetime import datetime

from fastapi import APIRouter
from . import claude_client, links, projects, steward
from .claude_client import ClaudeError, Declined
from .core import ISTANBUL, began, name_key, now, source_time, unpack
from .projects import called, cards, chosen, found, names, props
from .readcache import answer, breathe
from .sources import asked, bare, flat, origins, plain, words

router = APIRouter(prefix='/api/v3/projects/reading')
STORE = None
STATE = {'running': False, 'left': 0, 'last_run': None, 'error': None}
BATCH = 58  # conversations in one question
QUIET = 600  # a short conversation is read when nothing was written for this many seconds
PATIENCE = 3 * 3600  # one that its kin gave a place is read, too, but can wait this long for company
FEW, LATE = 8, 86400  # orders that nothing places wait until there are more than these, or for a day
PAUSE = 900  # seconds between two questions, twice as long after each failure
_wake = threading.Event()

READ = '''You keep the list of one person's projects. The projects are found in the conversations this person holds with AI agents, never in folder names.
You get the list as it stands and the next conversations in order of time (title, date, folder, some of what the person wrote). Say for every conversation which project it belongs to.

A project is something the person makes, builds, runs or prepares and that goes on or has a name of its own: a game, an app, a website, a channel, an automation, a film or album, a service. One conversation is enough when the thing is named and real work was done on it.
Not a project (null): questions, computer and account trouble, installing or trying out somebody else's tool, one-off favours (a logo, a picture, a summary, a chart), an idea that was only talked about, small talk, greetings, connection tests. A tool or model the person only tries out is not their project.

- What is said decides. A folder is a hint and no more: people start in the wrong folder, keep several things in one folder, and rename a project without renaming its folder. Never call a project by its folder when the conversation has a name for it.
- One thing is one project: its versions, rebuilds, copies, tests, website, store page, trailer, pictures, assets and the tools made only for it belong to it. Do not list them separately.
- The pieces of one series are one project: the videos of a channel, the books of an audiobook channel, the clips of an album, the demo websites that show what a business can do.
- What stands on its own is a project of its own: two channels, two games, two apps, the websites of two customers, the clips for two artists. That they are alike, share a folder, a studio or a tool, or are talked about together does not make them one. Never put a conversation into a project of the list only because the project is similar: then it belongs to a new one or to none.
- Name: what the person calls it now, spelled the way they write it, but not in capitals only (abbreviations excepted). Without a name, a short plain description in the person's language. When a project of the list has got a new name, put it under "renamed" and use the new name from then on.
- Orders written by programs or agents ("You are the reviewer ...") belong to the project they serve. They never start a new one.
- If a conversation gives no clue (only a greeting), say null. If two projects are discussed, choose the one the work was done on.
- What the person decided about the list stands.

Answer with JSON only:
{"links": {"<number>": "<project name>" or null, ... one entry for every conversation},
 "new": [{"name": "...", "about": "one short sentence in the person's language", "also": ["other names of its own that it goes by; no descriptions, no everyday words"]}],
 "renamed": [{"from": "...", "to": "..."}]}
Every name in "links" is in the list or in "new".'''
TIDY = '''You look after the list of one person's projects. Every entry was found while reading their conversations with AI agents one after the other, so the same thing can be on the list twice, or without being a project at all. Put the list in order.

You get every entry with its other names, a sentence about it, how many conversations of the person it has, when they took place, and what some of them were about.

- "merge": two entries are one thing under two names: an earlier and a later name or version of it, a piece of a series and the series, or something that was made only for the other one and is of no use without it. What is published, used or sold by itself stays by itself, even if its name contains the name of the other one, if it makes use of the other one, or if both are of the same kind or lie in the same folder: two channels, two games, two apps, the websites of two customers, the clips for two artists.
- "drop": not a project of this person: a one-off favour or question, a tool of somebody else that was only tried out, something that was talked about once and never begun.
Change only what you are sure of. An entry that is fine is not mentioned. Both can be empty. What the person decided about the list stands.

Answer with JSON only:
{"merge": [{"from": "...", "into": "...", "why": "one short sentence in the person's language"}], "drop": [{"name": "...", "why": "one short sentence in the person's language"}]}'''


def setup(store):
    global STORE
    STORE = store
    threading.Thread(target=worker, name='project-reader', daemon=True).start()


def tell(**changes):
    """What the reading is doing; an open page hears about it."""
    STATE.update(changes)
    STORE.changed('project_reading')


# ---- what is read ------------------------------------------------------------------------
# "cross join" has it go through the small table and look up the few that are left in the large one.
WAITING = 'select l.*,c.hash,c.title,c.cwd,c.last_at from conversation_links l cross join conversations c using(agent,session_id) where '


def unread(quiet=True):
    """Conversations of the person that Claude has not read, or not since they grew to three times their length; a greeting
    alone says nothing, and what goes on from another conversation has its project. And of the orders that nothing places,
    the latest of each kind."""
    db, before = STORE.reader(), time.time() - QUIET
    often = {tuple(r) for r in db.execute('select agent,opening from conversation_links where said=1 and length(opening)>40 group by 1,2 having count(*)>2')}

    def program(r):  # the same words again and again come from a script
        return r['held'] == 'program' or r['said'] == 1 and (r['agent'], r['opening']) in often
    held = [r for r in db.execute(WAITING + "l.held='person' and l.rule not in ('user','agent','parent') and l.said>=3*l.heard order by l.at")
            if not program(r) and (r['said'] != 1 or len(r['opening'].split()) > 2) and (not quiet or r['said'] > 2 or source_time(r['last_at']) < before)]
    orders = {(r['agent'], r['opening']): r for r in db.execute(WAITING + 'l.project is null and l.heard=0 and l.said>0 order by l.at') if program(r)}
    return held, list(orders.values())


def day(moment):
    return datetime.fromtimestamp(moment, ISTANBUL).date().isoformat() if moment else '?'


def written(row):
    """What the person wrote in a conversation, each message on one line and without what they pasted."""
    turns = unpack(STORE.reader().execute('select messages from conversations where hash=?', (row['hash'],)).fetchone()[0])
    return [' '.join(re.sub(r'<pasted_content[^>]*>[\s\S]*?(?:</pasted_content>|$)', '[pasted text]', text).split()) for text in words(turns)]


def gist(row, first=420, later=6, each=170):
    """A conversation in a few lines: enough to tell what it was about."""
    mine = written(row)
    telling = [text for text in mine[1:] if len(text) > 24] or mine[1:]
    step = max(1, len(telling) / later)
    picked = [telling[int(i * step)] for i in range(min(later, len(telling)))]
    if telling and telling[-1] not in picked:
        picked.append(telling[-1])
    folder = re.sub('^' + re.escape(links.HOME_), '~', re.sub('^' + re.escape(links.WORKSPACE_), '~workspace', (row['cwd'] or '').replace('/', '\\'), flags=re.I), flags=re.I)
    named = Counter()
    for path, times in json.loads(row['named'] or '{}').items():
        named[path.split('\\')[0]] += times
    lines = [f"title: {' '.join((row['title'] or '').split())[:120]}",
             f"when: {day(row['at'])} · agent: {row['agent']} · {len(mine)} messages by the {row['held']} · folder: {folder[:110] or '-'}"]
    lines += ['first: ' + text[:first] for text in mine[:1]]
    if picked:
        lines.append('later: ' + ' | '.join(text[:each] for text in picked))
    if named:
        lines.append('folders named: ' + ', '.join(f'{path} ×{times}' for path, times in named.most_common(4)))
    return '\n'.join(lines)


def decided():
    """What the person said about the list."""
    everything, listed = cards(dismissed=True), {c['id']: c['title'] for c in cards()}
    named = [c['title'] for c in cards() if chosen(c)]
    none = [c['title'] for c in everything if props(c).get('dismissed') == 'user']
    apart = {' / '.join(sorted((c['title'], listed[other]))) for c in cards() for other in props(c).get('apart') or () if other in listed}
    return ''.join(f'\n{what}: {"; ".join(sorted(which))}' for what, which in (
        ('Projects the person named', named), ('No projects, the person said', none), ('Not the same, the person said', apart)) if which)


def entry(card):
    also = props(card).get('aliases')
    return f"- {card['title']}{' (also: ' + ', '.join(also) + ')' if also else ''}: {(props(card).get('purpose') or '')[:200]}"


# ---- reading -----------------------------------------------------------------------------
def read(rows):
    """Let Claude read these conversations and keep what it found. When it declines to, it gets each half by itself, so that one
    conversation does not cost the others their answer."""
    listed = '\n'.join(entry(c) for c in cards() if found(c)) or '(empty)'
    prompt = f'The list so far:\n{listed}{decided()}\n\nThe next conversations:\n\n' + '\n\n'.join(f'#{number}\n{gist(row)}' for number, row in enumerate(rows, 1))
    try:
        answer = claude_client.ask_json(prompt, READ, claude_client.MODEL, timeout=600)[0]
    except Declined:
        if len(rows) > 1:
            read(rows[:len(rows) // 2])
            read(rows[len(rows) // 2:])
            return
        answer = {}
    if not isinstance(answer, dict):
        raise ClaudeError('Claude projeleri beklenen biçimde yazmadı.')
    belongs = answer.get('links') or {}
    with STORE.lock:
        for change in answer.get('renamed') or ():
            card, name = called(change.get('from') or ''), (names(change.get('to') or '') or [''])[0]
            if card and found(card) and not chosen(card) and name_key(name) not in ('', name_key(card['title'])):
                projects.rename(card, name, f'Konuşmalarda artık “{name}” diye geçiyor.')
        for new in answer.get('new') or ():
            projects.add(new.get('name') or '', new.get('about'), [name for name in new.get('also') or () if isinstance(name, str)])
        for number, row in enumerate(rows, 1):
            if str(number) in belongs:  # what it did not answer for keeps the place its kin gave it
                name = belongs[str(number)] or ''
                STORE.db.execute("update conversation_links set project=?,rule='claude' where agent=? and session_id=? and rule<>'user'",
                                 (STORE.project_name(name) or projects.add(name), row['agent'], row['session_id']))
            # What nothing places is asked about once, however often the same order comes.
            STORE.db.execute('update conversation_links set heard=max(said,1) where agent=? and (session_id=? or project is null and opening=?)', (row['agent'], row['session_id'], row['opening']))
        STORE.db.commit()
    links.settle(STORE)


def tidy():
    """The whole list at once: what is on it twice, and what is no project."""
    held, blocks = defaultdict(list), []
    for r in STORE.reader().execute(WAITING + f"l.held='person' and l.project<>'' and l.rule in {links.JUDGED} order by l.at"):
        held[r['project']].append(r)
    for card in cards():
        rows = held.get(card['title'])
        if rows:
            longest = sorted(sorted(rows, key=lambda r: -r['said'])[:5], key=lambda r: r['at'])
            blocks.append('\n'.join([entry(card), f"  {len(rows)} conversations, {day(rows[0]['at'])} to {day(rows[-1]['at'])}",
                                     *(f"  · {day(r['at'])} ({r['said']} messages) " + ' | '.join(text[:130] for text in [t for t in written(r) if len(t) > 24][:3]) for r in longest)]))
    result = claude_client.ask_json('\n\n'.join(blocks) + '\n' + decided(), TIDY, claude_client.MODEL, effort='high', timeout=600)[0]
    with STORE.lock:
        for change in result.get('merge') or ():
            card, into = called(change.get('from') or ''), called(change.get('into') or '')
            if card and into and card['id'] != into['id'] and not chosen(card) and into['id'] not in (props(card).get('apart') or ()):
                projects.merge(card, into, str(change.get('why') or '')[:300])
        for change in result.get('drop') or ():
            card = called(change.get('name') or '')
            if card and not chosen(card):
                projects.dismiss(card, str(change.get('why') or 'Proje değil.')[:300])
        STORE.meta('projects_tidied', ' '.join(c['id'] for c in cards()))
    links.settle(STORE)


def keep():
    """Version 1 made a card for every folder. What the person decided about one there, its name or that it is put away, stands
    before anybody reads."""
    for card in [c for c in cards() if not found(c)]:
        now_ = card['title'], bool(card.get('archived'))
        before = [h['previous'] for h in STORE.note(card['id']).get('history', []) if h.get('actor') == 'user' and h.get('previous')]
        if any((was.get('title', now_[0]), bool(was.get('archived'))) != now_ for was in before):
            projects.write(card, 'Klasörden gelmişti; adına ya da arşivde durmasına sen karar verdiğin için böyle kaldı.', properties={'origin': 'manual'})


def retire():
    """Cards that only a folder made and that no conversation speaks of go to the archive. One that the person worked with is a project."""
    busy = {props(n).get('project_id') for n in STORE.records() if n.get('entity_type') == 'task'}
    for card in [c for c in cards() if not found(c)]:
        if card['id'] in busy or any(h.get('actor') == 'user' for h in STORE.note(card['id']).get('history', [])):
            projects.write(card, 'Klasörden gelmişti; üzerinde çalıştığın için proje olarak kaldı.', properties={'origin': 'manual'})
        else:
            projects.put_away(card, 'unspoken', 'Bu ad yalnız bir klasördü; hiçbir konuşma ondan proje olarak söz etmiyor.')
    with STORE.lock:
        STORE.flush()


def alone():
    """No Claude, and there never was one here. One that is only away for a while is waited for."""
    return not (claude_client.routes() or claude_client.api_key() or STORE.reader().execute("select 1 from conversation_links where rule='claude' limit 1").fetchone())


def by_folder(rows):
    """Without Claude nobody reads. Then the folder in which the person held a conversation has to name its project: the one
    that version 1 made a card for, the one that lies in the workspace, or elsewhere the very folder."""
    held, made = defaultdict(list), {links.clean(props(c).get('folder')): c['title'] for c in cards(dismissed=True)}
    for row in rows:
        around = [folder for folder in links.around(row['place']) if folder[0] != '~']
        if around and row['project'] is None:
            own = next((folder for folder in around if folder in made), None)
            held[own or next((folder for folder in reversed(around) if folder.startswith(links.WORKSPACE_)), around[0])].append(row)
    if not held:
        return
    with STORE.lock:
        for folder, inside in held.items():
            cwd = inside[-1]['cwd'].replace('/', '\\')
            at = cwd.lower().find(folder)
            name = made.get(folder) or (cwd[at:at + len(folder)] if at >= 0 else folder).rpartition('\\')[2]
            name = STORE.project_name(name) or projects.add(name)
            STORE.db.executemany("update conversation_links set project=?,rule='folder' where agent=? and session_id=?", [(name, r['agent'], r['session_id']) for r in inside])
        STORE.db.commit()
    links.settle(STORE)


def catch_up(asked=False):
    """Read what is waiting; whether there was anything."""
    keep()
    for (name,) in STORE.reader().execute("select distinct project from conversation_links where rule='agent' and project<>''").fetchall():
        if not STORE.project_name(name):  # somebody named it when they began to talk
            projects.add(name)
    held, orders = unread(quiet=not asked)
    if not claude_client.routes():
        if alone():
            by_folder(held)
            retire()
        return False
    now_ = time.time()
    few = 0 if asked or any(source_time(r['last_at']) < now_ - LATE for r in orders) else FEW
    if not (asked and held or len(orders) > few or any(r['project'] is None or source_time(r['last_at']) < now_ - PATIENCE for r in held)):
        return False
    try:
        for start in range(0, len(held), BATCH):
            tell(running=True, left=len(held) - start)
            read(held[start:start + BATCH])
        orders = unread()[1]  # the reading gave most of them their place
        for start in range(0, len(orders) if len(orders) > few else 0, BATCH):
            tell(running=True, left=len(orders) - start)
            read(orders[start:start + BATCH])
        if sum(c['id'] not in (STORE.meta('projects_tidied') or '') for c in cards() if found(c)) > 3:
            tidy()
        retire()
    finally:
        tell(running=False, left=0, last_run=now())
    return True


def opens_with(turns, title):
    """Whether this title only repeats how the conversation begins, or says nothing."""
    return bare(flat(title)) or flat(next(asked(turns), '')).startswith(flat(title))


def fill():
    """The facts of conversations that were captured before links.py kept them, and a title that says something; how many there
    were. Until the first reading they keep the project they had."""
    known, db = origins(), STORE.reader()
    missing = [r[0] for r in db.execute("""select hash from conversations c where not exists (select 1 from conversation_links l
        where l.agent=c.agent and l.session_id=c.session_id) order by last_at""")]
    for start in range(0, len(missing), 25):
        with STORE.lock:
            for sha in missing[start:start + 25]:
                r = db.execute('select agent,session_id,title,cwd,created,messages from conversations where hash=?', (sha,)).fetchone()
                if r:
                    turns, kin = unpack(r['messages']), known.get((r['agent'], r['session_id']), {})
                    c = {'agent': r['agent'], 'id': r['session_id'], 'cwd': r['cwd'], **{key: value for key, value in kin.items() if value not in ('', None)}}
                    # The title was a name or how the conversation begins. Codex's own list says what is a name.
                    c['title'] = plain(c.get('title') or ('' if r['agent'] == 'Codex' or opens_with(turns, r['title']) else r['title']))
                    row = {**links.facts(c, turns, began(r['created'], turns)), 'project': None, 'rule': '', 'heard': 0}
                    links.write(STORE, row)
                    title = STORE.called(row, turns)
                    if title != r['title']:
                        STORE.db.execute('update conversations set title=? where hash=?', (title, sha))
                        STORE._index_turns(sha, title, turns)
            STORE.db.commit()
        breathe()
    if missing:
        STORE.evidence = None
        with STORE.lock:
            STORE.db.execute("insert into history(history) values('optimize')")
            STORE.db.commit()
    return len(missing)


def worker():
    failures, ready, first, settled = 0, 0, fill(), False
    while True:
        asked = _wake.wait(300)
        _wake.clear()
        if not STORE.status.get('last_scan') or not (asked or steward.settings().get('auto') and (first or time.monotonic() >= ready)):
            continue  # after the first start the conversations have to be collected before anybody reads them
        try:
            if not settled:  # an update can have brought other rules
                links.settle(STORE)
                settled = True
            if catch_up(asked or first):
                ready = time.monotonic() + PAUSE
            failures = first = 0
            if STATE['error']:
                tell(error=None)
        except Exception as error:  # noqa: BLE001 - one failure must not end the reading for good
            failures += 1
            ready = time.monotonic() + min(PAUSE * 2 ** failures, 86400)
            tell(error=str(error)[:300])


# ---- API ---------------------------------------------------------------------------------
def state():
    return {**STATE, 'waiting': len(unread(quiet=False)[0]), 'available': bool(claude_client.routes()), 'alone': alone(), 'auto': bool(steward.settings().get('auto'))}


@router.get('')
def state_answer():
    return answer(STORE, 'project-reading', ('project_reading', 'projects', 'conversations', 'steward'), state)


@router.post('')
def read_now():
    _wake.set()
    return state()

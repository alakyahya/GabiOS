"""The person's projects: a list that grows out of what they say to their agents.

project_reader.py lets Claude read the conversations and finds the projects; links.py gives every conversation its place.
Here is the list itself. A project is a card (a record of the type 'project') that knows the names it had before; nothing on
the disk makes one. What the person decides about a card (its name, that it is no project, that two are not one) stands.
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Body, HTTPException
from . import links, steward
from .core import FOLDER_BORN, name_key, now, source_time
from .readcache import answer

router = APIRouter(prefix='/api/v3/projects')
STORE = None


def setup(store):
    global STORE
    STORE = store


# ---- cards ----------------------------------------------------------------------------
def props(card):
    return card.get('properties') or {}


def cards(dismissed=False):
    """The projects, archived ones too; with `dismissed`, also the cards that turned out to be no project of their own."""
    return [n for n in STORE.records() if n.get('entity_type') == 'project' and (dismissed or not props(n).get('dismissed'))]


def found(card):
    """Whether this is a project somebody spoke of, and not only the name of a folder."""
    return not props(card).get('dismissed') and props(card).get('origin') not in FOLDER_BORN


def called(name, dismissed=False):
    """The card of the project that has this name, or had it before."""
    key = name_key(name)
    kept = sorted(cards(dismissed), key=lambda n: bool(props(n).get('dismissed')))
    return key and (next((n for n in kept if name_key(n['title']) == key), None) or next((n for n in kept if key in map(name_key, props(n).get('aliases') or ())), None)) or None


def names(*given, without=''):
    """Names in the spelling they came in first, each once."""
    spelled = {}
    for name in given:
        spelled.setdefault(name_key(name), ' '.join(str(name).split())[:120])
    return [name for key, name in spelled.items() if key and key != name_key(without)]


def write(card, why, properties=None, by='Kâhya', **changes):
    current = STORE.note(card['id'])
    if 'title' in changes:
        changes.update(project=changes['title'], scope=changes['title'])
    return STORE.put_note({'id': card['id'], **changes, 'properties': {**props(current), **(properties or {})},
                           'history': [{'text': ('' if by == 'user' else by + ': ') + why, 'time': now(), 'actor': by}, *current.get('history', [])]}, write=False, actor=by)


def put_away(card, how, why, into=None, by='Kâhya'):
    """This card is no project of its own. Nothing is deleted: the archive keeps it, and its tasks go to `into`."""
    write(card, why, archived=True, properties={'dismissed': how}, by=by)
    for task in [n for n in STORE.records() if into and n.get('entity_type') == 'task' and props(n).get('project_id') == card['id']]:
        write(task, f'“{into["title"]}” projesine taşındı.', properties={'project_id': into['id']}, by=by)


def add(name, about='', also=()):
    """The title of the project of this name, with a new card if there is none; '' when the person said that it is no project.
    A card that only stands for a folder, or was put away, becomes the card of the project that turns out to have its name."""
    name = (names(name) or [''])[0]
    card = called(name, dismissed=True)
    if not name or card and props(card).get('dismissed') == 'user':
        return ''
    if card and found(card):
        return card['title']
    also = [alias for alias in also if not ((other := called(alias)) and found(other))]  # a name belongs to one project
    old = [c for c in {c['id']: c for c in (card, *(called(alias, dismissed=True) for alias in also)) if c}.values() if props(c).get('dismissed') != 'user']
    aliases = names(*also, *(n for c in old for n in (c['title'], *(props(c).get('aliases') or ()))), without=name)
    known = {'purpose': str(about or '').strip()[:600], 'next_step': '', 'state': 'unknown'}
    # `filled` tells the steward that these are not the person's own words, so it may keep them up to date.
    told, why = {**known, 'filled_by': 'Kâhya', 'filled': {**known, 'at': ''}}, 'Proje konuşmalarda bulundu.'
    if old:
        was = props(old[0])
        filled = was.get('filled') or (was if was.get('filled_by') else {})  # the first cards only say that the steward wrote them
        own = {key: was[key] for key in known if was.get(key) and was[key] != filled.get(key)}  # what the person wrote stays
        write(old[0], why, title=name, archived=False, properties={**told, **own, 'aliases': aliases, 'origin': 'conversations', 'dismissed': None})
        for other in old[1:]:
            put_away(other, 'merged', f'“{name}” ile aynı proje.', old[0])
    else:
        STORE.put_note({'title': name, 'project': name, 'body': '', 'kind': 'Proje', 'status': 'Taslak', 'entity_type': 'project', 'source': 'GabiOS · konuşmalar',
                        'properties': {**told, 'blocker': '', 'aliases': aliases, 'origin': 'conversations'},
                        'history': [{'text': 'Kâhya: ' + why, 'time': now(), 'actor': 'Kâhya'}]}, write=False, actor='Kâhya')
    return name


def chosen(card):
    """Whether the person gave the project its name, or said that it is one: then nobody else changes that."""
    return bool(props(card).get('kept')) or props(card).get('origin') == 'manual'


def by_person(old, title, properties):
    """The properties of a card that the person makes or edits: whatever made it, from now on it is a project because they say so."""
    was = props(old or {})
    properties = {**properties, 'origin': 'manual' if was.get('origin') in (None, *FOLDER_BORN) else was['origin']}
    if old and title != old['title']:
        properties.update(aliases=names(old['title'], *(properties.get('aliases') or ()), without=title), kept=True)
    return properties


def leads_elsewhere(before, after):
    """Whether a name leads to another project than before."""
    def known(card):
        return card and (card['title'], tuple(props(card).get('aliases') or ()), props(card).get('dismissed'), props(card).get('origin') in FOLDER_BORN)
    return known(before) != known(after)


# ---- changes to the list ----------------------------------------------------------------
# After any of these links.settle() gives conversations and records their place under the new names, and writes the pages.
def snapshot(*changed):
    """What taking a change back needs: these cards, and what is judged to be theirs or filed under their names."""
    titles, ids = [card['title'] for card in changed], [card['id'] for card in changed]
    judged = STORE.db.execute(f"select agent,session_id,project,rule,heard from conversation_links where rule in {links.JUDGED} and project in ({','.join('?' * len(titles))})", titles)
    return {'title': titles[0], 'undo': {
        'cards': {c['id']: {'title': c['title'], 'archived': bool(c.get('archived')), 'aliases': props(c).get('aliases') or [], 'dismissed': props(c).get('dismissed')} for c in changed},
        'links': [list(row) for row in judged],
        'notes': {n['id']: [n['project'], props(n).get('project_id')] for n in STORE.records() if n['id'] not in ids and (n['project'] in titles or props(n).get('project_id') in ids)}}}


def rename(card, name, why):
    """The project is called something else now; the old name goes on leading to it."""
    other = called(name)
    if other and other['id'] != card['id']:
        return merge(card, other, why)
    before = snapshot(card)
    write(card, why, title=name, properties={'aliases': names(card['title'], *(props(card).get('aliases') or ()), without=name)})
    return steward.log('list', card, 'rename_project', why, before, {'title': name})


def merge(card, into, why, by='Kâhya'):
    """Two cards were one project: `into` keeps its name and gets everything the other one had."""
    before = snapshot(card, into)
    write(into, f'“{card["title"]}” ile birleşti. {why}', by=by, properties={'aliases': names(*(props(into).get('aliases') or ()), card['title'], *(props(card).get('aliases') or ()), without=into['title'])})
    put_away(card, 'merged', f'“{into["title"]}” ile birleşti. {why}', into, by)
    return steward.log('list', card, 'merge_project', why, before, {'title': into['title']})


def dismiss(card, why, by='Kâhya'):
    """This is no project; its conversations belong to none."""
    before = snapshot(card)
    put_away(card, 'user' if by == 'user' else 'dropped', why, by=by)
    with STORE.lock:
        STORE.db.execute(f"update conversation_links set project='' where rule in {links.JUDGED} and project=?", (card['title'],))
        STORE.db.commit()
    return steward.log('list', card, 'drop_project', why, before, {})


def take_back(before):
    """Undo one of the three. The person has decided with that, and the same change is not made again. What they placed somewhere
    themselves since then stays there."""
    ids = list(before['cards'])
    with STORE.lock:
        left = {'', 'Genel', *(STORE.note(id)['title'] for id in ids)}  # where the change has put things
        for id, was in before['cards'].items():
            decided = {'apart': [other for other in ids if other != id]} if len(ids) > 1 else {'kept': True}
            aliases = names(*was['aliases'], STORE.note(id)['title'], without=was['title'])  # what was found under the other name since then
            write({'id': id}, 'Listedeki değişiklik geri alındı.', by='user', title=was['title'], archived=was['archived'], properties={'aliases': aliases, 'dismissed': was['dismissed'], **decided})
        for agent, session, project, rule, heard in before['links']:
            STORE.db.execute(f"update conversation_links set project=?,rule=?,heard=? where agent=? and session_id=? and project in ({','.join('?' * len(left))}) and (rule<>'user' or ?='user')",
                             (project, rule, heard, agent, session, *left, rule))
        for id, (project, owner) in before['notes'].items():
            note = STORE.note(id)
            if note['project'] in left and (note['project'], props(note).get('project_id')) != (project, owner):
                if owner:
                    note['properties'] = {**props(note), 'project_id': owner}
                STORE.refile(note, project)
        STORE.db.commit()
        links.settle(STORE)


def bring_back(card):
    """The person says that it is a project after all: with everything that it had when it was put away."""
    change = STORE.db.execute("select id from steward_actions where target_id=? and action in ('drop_project','merge_project') and undone_at is null order by id desc", (card['id'],)).fetchone()
    if change:
        steward.undo(change['id'])
    origin = props(card).get('origin')
    write(card, 'Proje olduğunu sen söyledin.', by='user', archived=False, properties={'dismissed': None, 'kept': True, 'origin': 'manual' if origin in (None, *FOLDER_BORN) else origin})
    links.settle(STORE)


# ---- what is known about each -------------------------------------------------------------
def stats():
    """Activity per project, out of its conversations and records."""
    of, latest = {}, {}

    def item(name):
        return of.setdefault(name, {'conversations': 0, 'agents': {}, 'last_activity': None, 'records': 0, 'valid': 0, 'folder': None})
    for row in STORE.sessions():
        if row['project']:
            known = item(row['project'])
            known['conversations'] += 1
            known['agents'][row['agent']] = known['agents'].get(row['agent'], 0) + 1
            latest[row['project']] = max(latest.get(row['project'], ''), row['last_at'])  # every time is UTC in one form
    for name, last in latest.items():
        moment = source_time(last)
        of[name]['last_activity'] = datetime.fromtimestamp(moment, tz=timezone.utc).isoformat() if moment > 0 else None
    for n in STORE.records(archived=False):
        if not n.get('entity_type') and not n.get('archived'):
            known = item(n.get('project', ''))
            known['records'] += 1
            known['valid'] += n.get('status') == 'Geçerli'
    for name, used in links.folders(STORE).items():
        item(name)['folder'] = used[0]
    for known in of.values():
        known['top_agent'] = max(known['agents'], key=known['agents'].get) if known['agents'] else None
    return {'projects': of}


@router.get('')
def stats_answer():
    return answer(STORE, 'project-stats', ('notes', 'conversations', 'projects'), stats)


# ---- what the person can do -------------------------------------------------------------------
def card_of(id):
    card = next((n for n in cards(dismissed=True) if n['id'] == id), None)
    if not card:
        raise HTTPException(404, 'Proje bulunamadı.')
    return card


@router.post('/{id}/merge')
def merge_projects(id: str, data: dict = Body(...)):
    card, into = card_of(id), card_of(str(data.get('into')))
    if card['id'] == into['id'] or props(card).get('dismissed') or props(into).get('dismissed'):
        raise HTTPException(422, 'Birleştirmek için iki ayrı proje gerekli.')
    action = merge(card, into, 'Aynı proje olduğunu sen söyledin.', 'user')
    links.settle(STORE)
    return {'action': action, 'project': into['id']}


@router.post('/{id}/dismiss')
def dismiss_project(id: str):
    card = card_of(id)
    if props(card).get('dismissed'):
        raise HTTPException(409, 'Bu zaten proje sayılmıyor.')
    action = dismiss(card, 'Proje olmadığını sen söyledin.', 'user')
    links.settle(STORE)
    return {'action': action}


MOVES = {}  # what the last choices of the person replaced, as long as a page can offer to take them back


@router.post('/choose')
def choose(data: dict = Body(...)):
    """The person says where conversations belong; an empty name means to no project. A name that is not on the list yet gets a card."""
    asked = [str(sha) for sha in list(data.get('conversations') or [])[:2000]]
    rows = [STORE.db.execute('select l.project,l.rule,l.heard,agent,session_id from conversations join conversation_links l using(agent,session_id) where hash=?',
                             (STORE.resolve_conversation(sha),)).fetchone() for sha in asked]
    if not rows or not all(rows):
        raise HTTPException(404, 'Konuşma bulunamadı.')
    name = ' '.join(str(data.get('project') or '').split())
    title = (STORE.project_name(name) or add(name)) if name else ''
    if name and not title:
        raise HTTPException(409, 'Bunun proje olmadığını söylemiştin. Arşivden geri getirebilirsin.')
    with STORE.lock:
        STORE.db.executemany("update conversation_links set project=?,rule='user' where agent=? and session_id=?", [(title, *row[3:]) for row in rows])
        STORE.db.commit()
        change = max(MOVES, default=0) + 1
        MOVES[change] = [tuple(row) for row in rows]
        MOVES.pop(change - 20, None)
    return {'project': title, 'followed': links.settle(STORE), 'change': change}


@router.post('/choose/{change}/undo')
def take_choice_back(change: int):
    with STORE.lock:
        rows = MOVES.pop(change, None)
        if not rows:
            raise HTTPException(404, 'Bu değişiklik artık geri alınamıyor.')
        STORE.db.executemany('update conversation_links set project=?,rule=?,heard=? where agent=? and session_id=?', rows)
        STORE.db.commit()
    links.settle(STORE)
    return {'moved': len(rows)}

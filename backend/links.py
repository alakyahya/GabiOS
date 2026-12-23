"""Which project a conversation belongs to.

Projects come out of what the person talks about with their agents (projects.py); a folder on the disk never makes one.
Claude reads the conversations the person held. All others (orders that agents and scripts write, a conversation that has
just begun) are placed here at once, by their kin that has a place already:
  parent  the conversation that started this one
  place   conversations held in the same folder
  named   the folders it talks about
  order   the same order, given before
`conversation_links` keeps the few facts these rules need, so everything can be placed again without opening a message.
"""
import hashlib
import json
import os
import re
import time
from bisect import bisect_left, insort
from collections import Counter, defaultdict
from functools import lru_cache
from urllib.parse import unquote

from .paths import HOME, WORKSPACE
from .readcache import remember
from .sources import unwrapped, words

TABLE = '''CREATE TABLE IF NOT EXISTS conversation_links(agent TEXT, session_id TEXT, held TEXT, at REAL, parent TEXT, place TEXT,
 named TEXT, name TEXT, opening TEXT, said INTEGER, project TEXT, rule TEXT, heard INTEGER, PRIMARY KEY(agent, session_id)) WITHOUT ROWID'''
COLUMNS = ('agent', 'session_id', 'held', 'at', 'parent', 'place', 'named', 'name', 'opening', 'said', 'project', 'rule', 'heard')
# As a reader wants it: who held the conversation, and the kind of order it began with. Scripts open dozens of conversations a day with
# the same kind of order; of the helpers of an agent only the answer is known. A conversation of its own has no kind.
HELD = '''coalesce(l.held,'person') held,case when l.held='person' and l.said<>1 then '' when l.name<>'' then l.name when l.held='' then 'helper'
 when length(l.opening)>40 then l.opening else '' end kind'''
# Somebody said it: the person, Claude after reading, the agent that held it, or, where there is no Claude, the folder the person chose for it.
JUDGED = ('user', 'claude', 'agent', 'folder')

HOME_, WORKSPACE_ = str(HOME).lower(), str(WORKSPACE).lower()
# Everything lies in these (the desktop, the documents, the day on which Codex began a chat); to have been held here says nothing
# about a conversation.
SHELF = re.compile(re.escape(HOME_) + r'\\(?:[^\\]+|onedrive[^\\]*\\[^\\]+|documents\\codex(?:\\\d{4}-\d\d-\d\d)?)')
SYSTEM = re.compile(r'[a-z]:\\(?:windows|program files|programdata)\b|' + re.escape(HOME_) + r'\\appdata\\')
NAMED = re.compile(re.escape(WORKSPACE.name) + r'(?:\\{1,2}|/)([^\\/\n"\'<>|*?`)\]]{2,60})(?:(?:\\{1,2}|/)([^\\/\n"\'<>|*?`)\]]{2,60}))?', re.I)
# Claude Code gives each conversation a folder for its own use; what works in there was started by it. The folder has the name
# of the conversation, or a number made of it.
SCRATCH = re.compile(r'\\temp\\claude\\(?:s\\(\d+)|[^\\]+\\([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}))(?:\\|$)')

# The Claude app gives a chat without a folder one of its own.
OWN = re.compile(r'.*\\scratch-workspaces\\.*\\scratch-[^\\]+')


# ---- facts --------------------------------------------------------------------------
def clean(folder):
    """A folder in the form in which two of them can be compared; '' for anything else."""
    path = re.match(r'(?:\\\\\?\\)?([A-Za-z]:\\[^\n"<>|*?`;:]*)', str(folder or '').replace('/', '\\'))
    return re.sub(r'\\{2,}', r'\\', path[1]).rstrip(' .\\').lower() if path else ''


def dashed(text):
    return re.sub(r'[^0-9a-z]+', '-', text.lower()).strip('-')


@lru_cache(4096)
def around(place):
    """The folder and those it lies in, nearest first, as far as they can stand for a piece of work."""
    own = OWN.match(place)
    if own:
        return [own[0]]
    # Agents call their folder in Temp after the folder they work for: "C--Users-x-Workspace-My-Game".
    slug = next((name[len(dashed(WORKSPACE_)) + 1:] for name in map(dashed, place.split('\\')) if name.startswith(dashed(WORKSPACE_) + '-')), '')
    if slug:
        return ['~' + slug[:end] for end in (len(slug), *(m.start() for m in reversed(list(re.finditer('-', slug)))))]
    found = []
    while '\\' in place and place not in (HOME_, WORKSPACE_) and not SYSTEM.match(place + '\\'):
        if not SHELF.fullmatch(place):
            found.append(place)
        place = place.rpartition('\\')[0]
    return found


def scratch(session_id):
    return f'{int.from_bytes(hashlib.sha256(session_id.encode()).digest()[:8]) % 10 ** 12:012}'


def facts(c, turns, at):
    """What the rules need to know about a conversation that began at `at`."""
    mine = [t for t in turns if t['role'] == 'user']
    texts = words(mine)
    place, first, origin = clean(c.get('cwd')), texts[0] if texts else '', (mine[0].get('source_origin') or {}).get('kind') if mine else ''
    starter = SCRATCH.search(place)
    parent = c.get('parent') or (starter[1] or starter[2] if starter and starter[2] != c['id'] else '')
    program = c.get('program')
    if program is None and origin in ('human', 'agent_task') and c['agent'] != 'Codex':
        program = origin == 'agent_task'
    if parent and c['agent'] != 'Hermes':  # Hermes goes on in another session when one gets too long: that is no order
        program = True
    if program is None:  # an order written by a program is one long message
        program = not texts or len(texts) == 1 and (len(first) > 500 or '\\.agents\\' in place + '\\')
    named = Counter()
    for t in turns[:60]:
        if WORKSPACE.name in t['text']:
            for top, below in NAMED.findall(unwrapped(t['text'])):
                named['\\'.join(unquote(part).strip().lower() for part in (top, below) if part.strip())] += 1
    return {'agent': c['agent'], 'session_id': c['id'], 'held': ('program' if program else 'person') if mine else '', 'at': at,
            'parent': parent, 'place': place, 'named': json.dumps(dict(named.most_common(8)), ensure_ascii=False) if named else '',
            'name': c.get('title') or '', 'opening': re.sub(r'\d+', '#', ' '.join(first.split()))[:70].casefold(), 'said': len(texts)}


# ---- rules --------------------------------------------------------------------------
def most(votes, share):
    """What at least this share of the votes says, or None."""
    if votes:
        project, count = Counter(votes).most_common(1)[0]
        if count >= share * len(votes):
            return project
    return None


def near(kept, at, count=5):
    """The projects of the few that lie closest to this time; `kept` is in order of time."""
    after = bisect_left(kept, (at,))
    before, found = after - 1, []
    while len(found) < count and (before >= 0 or after < len(kept)):
        if after == len(kept) or before >= 0 and at - kept[before][0] <= kept[after][0] - at:
            found.append(kept[before][1])
            before -= 1
        else:
            found.append(kept[after][1])
            after += 1
    return found


class Evidence:
    """What is known about the kin of a conversation: read from the table once, then kept up as conversations arrive."""

    def __init__(self, store, rows):
        self.name = store.project_name
        self.of = {}  # session -> project, '' when it has none
        self.times = Counter()  # folder -> how many judged conversations were held in it or below it
        self.inside, self.below = defaultdict(list), defaultdict(list)  # folder -> [(when, project)] of those that have one, in order of time
        self.orders = defaultdict(list)  # (agent, how it begins) -> [(when, project)]
        for row in rows:
            self.learn(row)

    def learn(self, row):
        project = row['project']
        if project is None:
            return
        self.of[row['session_id']] = project
        if row['agent'] == 'Claude':
            self.of[scratch(row['session_id'])] = project
        # What the person says about orders holds for these orders, not for whatever else was held in their folder.
        if row['rule'] in JUDGED and (row['held'] == 'person' or row['rule'] != 'user'):
            for folder in around(row['place']):
                for name in (folder, '~' + dashed(folder[len(WORKSPACE_):])) if folder.startswith(WORKSPACE_ + '\\') else (folder,):
                    self.times[name] += 1
                    if project:
                        insort((self.inside if folder == row['place'] else self.below)[name], (row['at'], project))
        # So does the person's own question when it was read and comes again in the same words.
        if len(row['opening']) > 20 and row['held'] == 'program' or len(row['opening']) > 40 and row['rule'] == 'claude' and row['said'] == 1:
            insort(self.orders[row['agent'], row['opening']], (row['at'], project))

    def worked(self, folder, at):
        """What was worked on in this folder at that time, by what was held in it or else by its name."""
        name = folder.rpartition('\\')[2]
        return most(near(self.inside.get(folder, ()), at), .6) or len(name) > 4 and self.name(name) or None

    def folder(self, folder, at):
        """The same, or by what was held in the folders below it; '' when only talk was held there, None when nothing is known."""
        below = self.below.get(folder, ())
        return self.worked(folder, at) or most(near(below, at), .6) or ('' if folder in self.times and not (self.inside.get(folder) or below) else None)

    def called(self, name):
        """The project that is worked on in the folder of this name."""
        found = [folder for folder in list(self.times) if folder.rpartition('\\')[2] == name.lower()]
        return found and self.folder(max(found, key=self.times.get), time.time())

    def parent(self, row):
        return self.of.get(row['parent'])

    def place(self, row):
        folders = around(row['place'])
        # That a folder is known itself says more than what was held somewhere below a nearer one.
        known = [self.worked(folder, row['at']) for folder in folders]
        if not any(known):
            known = [self.folder(folder, row['at']) for folder in folders]
        return next((project for project in known if project), '' if '' in known else None)

    def named(self, row):
        votes = Counter()
        for path, times in json.loads(row['named'] or '{}').items():
            parts = path.split('\\')
            for depth in range(len(parts), 0, -1):
                # A sentence may run on after the name: "Workspace\\My Game klasöründe çalış".
                name = parts[depth - 1].split(' ')
                known = (self.folder('\\'.join([WORKSPACE_, *parts[:depth - 1], ' '.join(name[:end]).rstrip('.,;:')]), row['at']) for end in range(len(name), 0, -1))
                project = next((p for p in known if p), None)
                if project:
                    votes[project] += times
                    break
        (project, times), *others = votes.most_common(2) or [(None, 0)]
        return project if times > 1 and times >= 2 * sum(count for _, count in others) else None

    def order(self, row):
        return most(near(self.orders.get((row['agent'], row['opening']), ()), row['at']), .8)

    def find(self, row, rules=('parent', 'place', 'named', 'order')):
        """(project, rule); the project is None when nothing speaks for one."""
        for rule in rules:
            project = getattr(self, rule)(row)
            if project is not None:
                return project, rule
        return None, ''


def evidence(store):
    if store.evidence is None:
        store.evidence = Evidence(store, store.db.execute('select * from conversation_links order by at').fetchall())
    return store.evidence


# ---- keeping the table ----------------------------------------------------------------
def write(store, row):
    store.db.execute(f"insert or replace into conversation_links({','.join(COLUMNS)}) values({','.join('?' * len(COLUMNS))})", [row[name] for name in COLUMNS])


def attach(store, c, turns, at):
    """Note the facts of a conversation that is new or has grown, and place it; its row of the table."""
    row = {**facts(c, turns, at), 'project': None, 'rule': '', 'heard': 0}
    old = store.db.execute('select * from conversation_links where agent=? and session_id=?', (c['agent'], c['id'])).fetchone()
    if old:  # another copy of the same conversation can have less of it, or know less about where it was held
        less = dict(old) if row['said'] < old['said'] else {}
        row = {**row, **less, **{name: old[name] for name in ('project', 'rule', 'heard')}, **{name: row[name] or old[name] for name in ('parent', 'place', 'name')}}
    declared = '' if c.get('project') in (None, '', 'Tümü') else str(c['project']).strip()[:120]
    if declared and row['rule'] != 'user':
        row.update(project=store.project_name(declared) or declared, rule='agent')
    elif row['rule'] not in JUDGED and not (old and old['project'] is not None and (old['parent'], old['place']) == (row['parent'], row['place'])):
        row['project'], row['rule'] = evidence(store).find(row)
    if not old or any(old[name] != row[name] for name in COLUMNS):
        write(store, row)
        if not old or old['project'] != row['project']:
            evidence(store).learn(row)
    return row


def settle(store):
    """Place everything again that nobody judged: after a judgment, or when a project got another name. How many got another place."""
    with store.lock:
        name = lru_cache(None)(store.project_name)  # no card changes while this holds the lock
        rows = [dict(r) for r in store.db.execute('select * from conversation_links order by at')]
        before = [(r['project'], r['rule']) for r in rows]
        judged = [r for r in rows if r['rule'] in JUDGED]
        for row in judged:
            row['project'] = row['project'] and (name(row['project']) or row['project'])
        store.evidence = known = Evidence(store, judged)
        known.name = name
        rest = [r for r in rows if r['rule'] not in JUDGED]
        # What is started comes after what starts it, so one pass in order of time is enough. The same order is the weakest sign:
        # it counts for what is left when everything else has its place.
        for rules in (('parent', 'place', 'named'), ('parent', 'order')):
            for row in rest:
                row['project'], row['rule'] = known.find(row, rules)
                known.learn(row)
            rest = [r for r in rest if r['project'] is None]
        known.name = store.project_name
        store.db.executemany('update conversation_links set project=?,rule=? where agent=? and session_id=?',
                             [(r['project'], r['rule'], r['agent'], r['session_id']) for r, was in zip(rows, before) if was != (r['project'], r['rule'])])
        store.db.execute('''update conversations set project=coalesce(l.project,'') from conversation_links l where l.agent=conversations.agent
            and l.session_id=conversations.session_id and conversations.project is not coalesce(l.project,'')''')
        store.db.commit()
        store.follow_conversations()
        store.flush()
    store.changed('projects')
    return sum((r['project'] or '') != (was[0] or '') for r, was in zip(rows, before))


def folders(store):
    """project -> the folders on the disk where it is worked on, the most used first."""
    return remember(store, 'project-folders', ('projects',), lambda: used_folders(store))


def used_folders(store):
    counted, named_, shared, known = defaultdict(Counter), {}, set(), evidence(store)
    for folder in [folder for folder in list(known.times) if folder[0] != '~']:
        votes = Counter(project for kept in (known.inside, known.below) for _, project in list(kept.get(folder, ())))
        if votes:
            named = store.project_name(folder.rpartition('\\')[2])  # its own name says whose it is, whatever else was done in it
            project, count = (named, votes.total()) if named else votes.most_common(1)[0]
            if count >= .8 * votes.total():
                counted[project][folder] = count
            if named:
                named_[folder] = named
                shared.update((above, named) for above in around(folder)[1:])
    for above, named in shared:  # a folder that holds the folder of another project belongs to nobody, unless it is called after one
        for project, votes in counted.items():
            if project != named and named_.get(above) != project:
                votes.pop(above, None)
    found = {}
    for project, votes in counted.items():
        mine = []
        for folder in sorted(votes, key=len):  # a folder inside one that is there already adds nothing
            if not any(folder.startswith(other + '\\') for other in mine) and os.path.isdir(folder):
                mine.append(folder)
        if mine:
            found[project] = [os.path.realpath(folder) for folder in sorted(mine, key=lambda folder: -votes[folder])]
    return found

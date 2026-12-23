"""One search over records, workspace items, conversations and files. Every word must occur, as the start of a word, however
it is written (Şarkı = sarki). Only what a page shows is read: previews come from the conversation or the file itself."""
import re
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException

from . import file_catalog, links
from .core import fold, redact
from .readcache import answer, remember

router = APIRouter()
STORE = None
KINDS = ('all', 'record', 'task', 'person', 'project', 'journal', 'conversation', 'file')
STOP = {'ve', 'ile', 'bir', 'bu', 'su', 'icin', 'ilgili', 'olan', 'bana', 'kanka', 'bul', 'goster', 'ara', 'hakkinda'}
ALIASES = {'kurallarim': 'kural', 'kurallari': 'kural', 'kurallar': 'kural', 'kuralini': 'kural', 'kararlar': 'karar', 'kararlari': 'karar', 'kararlarim': 'karar',
           'notlarim': 'not', 'notlari': 'not', 'mesajlar': 'mesaj', 'gorevler': 'gorev', 'projeler': 'proje', 'tercihler': 'tercih', 'hafizam': 'hafiza', 'hafizami': 'hafiza'}
_plural = re.compile(r'(.{3,}?)(?:lar|ler)(?:imiz|imizdan|imizde|imizden|imizi|im|imi|i|in|ini|da|de|dan|den|a|e)?')
_day = re.compile(r'\d{4}-\d{2}-\d{2}')
_marks, _link = re.compile(r'\*\*|`+|(?:^|(?<=\n))#+ '), re.compile(r'\[([^\]]+)\]\([^)\s]+\)')
_written = defaultdict(str)  # letter -> every way it is written: s -> sSşŞšŚ...
for _letter in map(chr, range(0x250)):
    if _letter.isalpha() and len(fold(_letter)) == 1:
        _written[fold(_letter)] += _letter
_reading = ThreadPoolExecutor(6, 'search-files')  # opening a file mostly means waiting for the virus scanner


def setup(store):
    global STORE
    STORE = store


def terms(query):
    result = []
    for word in re.findall(r'[^\W_]+', fold(query)):
        if word in STOP or len(word) < 2:
            continue
        word = ALIASES.get(word, word)
        plural = _plural.fullmatch(word) if len(word) > 5 else None
        word = plural[1] if plural else word
        if word not in result:
            result.append(word)
    return result[:12]


@lru_cache(maxsize=100)
def _any_of(words):
    return re.compile('|'.join(''.join(f'[{_written[c]}]' if c in _written else re.escape(c) for c in word) for word in words))


def first_place(text, words):
    """Where the first of the words begins, however it is written; None when none of them does."""
    for found in _any_of(tuple(words)).finditer(text):
        if not found.start() or not text[found.start() - 1].isalnum():
            return found.start()
    # Accents can also be characters of their own.
    return None if text.isascii() else next((m.start() for m in re.finditer('(?:[^\\W_]|[\u0300-\u036f])+', text) if fold(m[0]).startswith(tuple(words))), None)


def preview(text, words, maximum=280):
    """The passage around the first place where one of the words stands."""
    at = first_place(text, words)
    if at is None:
        return text[:maximum]
    start = max(0, at - 65)
    end = min(len(text), start + maximum)
    return ('…' if start else '') + text[start:end].strip() + ('…' if end < len(text) else '')


def spoken(text):
    """A passage of a message or record without its Markdown marks."""
    return _marks.sub('', _link.sub(r'\1', text))


def file_preview(text, words):
    """The same for a part of a file, with secrets hidden. They are looked for around the passage only, from a gap between
    two words far enough before it: whatever reaches into the passage then lies in there as a whole."""
    at = first_place(text, words) or 0
    gap = max(text.rfind(' ', 0, max(0, at - 1000)), text.rfind('\n', 0, max(0, at - 1000)), 0)
    return preview(redact(text[max(0, gap - 100):at + 1000]), words)


def stamp_day(value):
    if isinstance(value, str) and _day.fullmatch(value):
        return value
    try:
        number = float(value)
        stamp = datetime.fromtimestamp(number / 1000 if abs(number) > 1e11 else number, tz=timezone.utc)
    except (ValueError, TypeError, OverflowError, OSError):
        try:
            stamp = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        except (ValueError, TypeError):
            return ''
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(ZoneInfo('Europe/Istanbul')).date().isoformat()


def date_filter(value, after, before):
    if not after and not before:
        return True
    day = stamp_day(value)
    return (not after or day >= after) and (not before or bool(day) and day <= before)


def searchable_notes():
    def text(note):
        return fold(' '.join(str(note.get(field, '')) for field in ('title', 'body', 'project', 'kind', 'tags', 'properties')))

    def named(note):  # a project is known under its other names, too
        return [fold(name) for name in (note['title'], *(note.get('properties', {}).get('aliases') or ()))]
    return remember(STORE, 'searchable-notes', ('notes',), lambda: [
        (n, text(n), named(n), fold(n.get('project', ''))) for n in STORE.records()
        if n.get('entity_type') != 'view' and not n.get('archived') and not n.get('excluded_curation')])


def starts(name, words):
    """Whether somebody who typed these words was typing this name."""
    return name[:len(words) - 1] == words[:-1] and name[len(words) - 1:] != [] and name[len(words) - 1].startswith(words[-1])


# Each of the three gives (score, kind, function that writes the finished row); only the rows of the page are written out.
def items(words, kind, project, status, after, before):
    for note, everything, names, group in searchable_notes():
        entity, props = note.get('entity_type'), note.get('properties', {})
        category = entity if entity in ('task', 'person', 'project', 'journal') else 'record'
        if kind not in ('all', category) or project and note.get('project') != project or not all(word in everything for word in words):
            continue
        state = props.get('status') if entity == 'task' else props.get('state') if entity == 'project' else note.get('status')
        moment = props.get('day') if entity == 'journal' else note.get('updatedAt')
        if status and state != status or not date_filter(moment, after, before):
            continue

        meant = next((n for n, name in enumerate(names) if starts(terms(name), words)), None) if entity == 'project' else None

        def row(note=note, category=category, state=state, moment=moment, other=props['aliases'][meant - 1] if meant else '', about=note.get('body') or props.get('purpose') or ''):
            return {'id': note['id'], 'title': note['title'], 'preview': 'Diğer adı: ' + other if other else spoken(preview(about, words)), 'project': note.get('project'), 'status': state,
                    'validity': note.get('validity'), 'updatedAt': note.get('updatedAt'), 'event_date': moment, 'why': 'Başlık veya içerik eşleşmesi'}
        title = ' '.join(names)
        yield 12 + 30 * (meant is not None) + sum(8 * (word in title) + 4 * (word in group) + 1 for word in words), category, row


def conversations(words, project, agent, after, before):
    """One row per conversation: the message that fits best, and how many of its messages have the words."""
    sessions, found = {s['hash']: s for s in STORE.sessions()}, {}
    for sha, turn, rank in STORE.turns_using(words):
        session = sessions.get(sha)
        if sha not in found and session and (not project or session['project'] == project) and (not agent or session['agent'] == agent) \
                and date_filter(session['started_at'], after, before):
            found[sha] = turn, rank
    counted = Counter()
    for sha, (turn, rank) in found.items():
        def row(sha=sha, turn=turn, session=sessions[sha]):
            if not counted:
                counted.update(owner for owner, _, _ in STORE.turns_using(words, ranked=False))
            turn = turn if counted[sha] else 0  # only the title has the words: open the conversation at its beginning
            text, role = STORE.turn(sha, turn)
            return {'id': f'{sha}:{turn}', 'title': session['title'], 'preview': spoken(preview(text, words)), 'project': session['project'], 'agent': session['agent'],
                    'role': role, 'created': session['started_at'], 'conversation': sha, 'turn': turn, 'matches': counted[sha],
                    'why': 'Konuşmada geçiyor' if counted[sha] else 'Konuşmanın adında geçiyor'}
        best = next(iter(found.values()))[1]
        yield 12 + 6 * rank / best, 'conversation', row


def files(words, project, status, after, before):
    now, found = time.time(), {}
    places = tuple(folder.lower() + '\\' for folder in links.folders(STORE).get(project, ())) if project else ()

    def wanted(row):
        return ((not status or row['status'] == status) and date_filter(row['changed'] / 1e9, after, before)
                and (not project or (row['folder'].lower() + '\\').startswith(places)))
    for row, named in file_catalog.called(words):
        if wanted(row):
            found[row['folder'], row['name']] = [row, None, 6 + 3 * named]
    for row, part, heavy in file_catalog.using(words):
        key = row['folder'], row['name']
        if key not in found and wanted(row):
            found[key] = [row, part, 10 if heavy else 7]
        elif key in found and found[key][1] is None:
            found[key][1] = part
            found[key][2] += 4 if heavy else 2
    for row, part, score in found.values():
        def finished(row=row, part=part):
            path = row['folder'] + '\\' + row['name']
            text = file_catalog.part_text(row, part) if part is not None else ''
            return {'id': path if part is None else f'{path}:{part}', 'title': row['name'], 'preview': file_preview(text, words) if text else file_catalog.shown(row)['detail'],
                    'path': path, 'chunk': part, 'size': row['size'], 'file_status': row['status'], 'metadata_only': row['status'] not in file_catalog.TEXT_STATUSES,
                    'why': 'Dosyanın adında geçiyor' if part is None else 'Dosyanın metninde geçiyor'}
        yield score + 2 / (1 + max(0, now - row['changed'] / 1e9) / 30 / 86400), 'file', finished


def search(q='', kind='all', project='', status='', limit=40, offset=0, after='', before='', agent=''):
    limit, offset, words = max(1, min(80, limit)), max(0, offset), terms(q)
    project, hits, ranked, place = '' if project == 'Tümü' else STORE.project_name(project) or project, [], [], Counter()
    if words:
        if kind not in ('conversation', 'file'):
            hits += items(words, kind, project, status, after, before)
        if kind in ('all', 'conversation') and not status:
            hits += conversations(words, project, agent, after, before)
        if kind in ('all', 'file'):
            hits += files(words, project, status, after, before)
    for score, category, row in sorted(hits, key=lambda hit: -hit[0]):
        # Each further row of a kind counts less, so that one kind does not fill the page.
        ranked.append((score / (8 + place[category]), category, row))
        place[category] += 1
    ranked.sort(key=lambda hit: -hit[0])
    page = [(score, category, _reading.submit(row).result if category == 'file' else row) for score, category, row in ranked[offset:offset + limit]]
    return {'items': [{'kind': category, 'score': round(score, 3), **row()} for score, category, row in page],
            'total': len(ranked), 'offset': offset, 'limit': limit, 'query': q, 'terms': words, 'hasMore': offset + limit < len(ranked),
            'bounded': True, 'total_meaning': 'matches_in_bounded_search_sample', 'file_index': search_status()}


@router.get('/api/v2/search')
def search_answer(q: str = '', kind: str = 'all', project: str = '', status: str = '', limit: int = 40, offset: int = 0, after: str = '', before: str = '', agent: str = ''):
    if len(q) > 400:
        raise HTTPException(422, 'Arama en fazla 400 karakter olabilir.')
    if kind not in KINDS:
        raise HTTPException(422, 'Desteklenmeyen arama türü.')
    for value in filter(None, (after, before)):
        try:
            if not _day.fullmatch(value):
                raise ValueError
            date.fromisoformat(value)
        except ValueError:
            raise HTTPException(422, 'Tarih YYYY-MM-DD olmalı.')
    if after and before and after > before:
        raise HTTPException(422, 'Başlangıç bitiş tarihinden sonra olamaz.')
    asked = (q, kind, project, status, limit, offset, after, before, agent)
    return answer(STORE, ('search', *asked), ('notes', 'conversations', 'projects', 'catalog'), lambda: search(*asked))


@router.get('/api/v2/search-status')
def search_status():
    state = file_catalog.STATE
    return {'ready': bool(state['finished']) and not state['last_error'], 'running': state['running'], 'indexed_files': state['text_indexed'] + state['partial_text'],
            'indexed_names': state['scoped_files'], 'errors': state['errors'], 'error': state['last_error'], 'last_run': state['finished']}

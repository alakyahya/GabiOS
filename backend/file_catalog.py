"""What lies in the configured roots and which words are in it. Never a whole-PC scan; source files are only read.

files.sqlite has a row per folder and file, and `texts` knows which 64 KB part of a file uses a word, without keeping any text.
What a page shows is read from the file itself; only the text of PDF pages and Office parts is kept, because taking it out
again is slow. `lists` has the names of neighbouring folders in their plain form, `names` which of the lists have a run of three letters.
"""
import hashlib
import json
import logging
import os
import re
import sqlite3
import stat
import threading
import time
import zipfile
import zlib
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException

from .core import fold, redact
from .journal import Journal
from .readcache import answer, breathe
from .sources import ROOTS

LOG = logging.getLogger('gabios')
router = APIRouter()
STORE = None
_worker = None
STATE = {'running': False, 'files': 0, 'scoped_files': 0, 'text_indexed': 0, 'partial_text': 0, 'excluded_technical': 0, 'errors': 0,
         'roots': [], 'started': None, 'finished': None, 'last_error': None}
EVERY, DAY = 300, 86400  # seconds between two looks at what changed, and between two complete walks

TEXT = {'.txt', '.md', '.mdx', '.json', '.jsonl', '.ndjson', '.yaml', '.yml', '.toml', '.ini', '.cfg', '.conf', '.csv', '.tsv', '.xml', '.html', '.htm',
        '.css', '.scss', '.sass', '.less', '.js', '.jsx', '.mjs', '.cjs', '.ts', '.tsx', '.py', '.pyi', '.cs', '.cpp', '.hpp', '.h', '.c', '.sql', '.sh',
        '.ps1', '.bat', '.cmd', '.rst', '.tex', '.srt', '.vtt', '.unity', '.asset', '.prefab', '.svg', '.go', '.rs', '.java', '.kt', '.swift', '.r',
        '.ipynb', '.properties', '.sln', '.csproj', '.props', '.targets', '.drawio', '.plist', '.gd', '.tscn', '.tres', '.gdshader'}
BINARY = {'.png', '.jpg', '.jpeg', '.gif', '.webp', '.ico', '.bmp', '.tif', '.tiff', '.avif', '.heic', '.mp3', '.wav', '.flac', '.ogg', '.m4a', '.aac', '.mp4',
          '.webm', '.mov', '.mkv', '.avi', '.exe', '.dll', '.pyd', '.pyc', '.pyo', '.bin', '.dat', '.zip', '.7z', '.rar', '.gz', '.tar', '.bz2', '.xz', '.woff',
          '.woff2', '.ttf', '.otf', '.fbx', '.blend', '.glb', '.pak', '.unitypackage', '.nupkg', '.whl', '.jar', '.lib', '.o', '.a', '.ctex', '.sample', '.scn'}
DOCUMENTS = {'.pdf', '.docx', '.xlsx', '.pptx'}
TECHNICAL = {'.git', 'node_modules', '.pnpm', '.venv', 'venv', '__pycache__', 'site-packages', '.mypy_cache', '.ruff_cache', '.pytest_cache', '.next',
             '.parcel-cache', '.turbo', '.vite', '.sandbox', '.sandbox-secrets'}
WEIGHTS = {'.gguf', '.safetensors', '.onnx', '.pt', '.pth'}
PROTECTED = {'anthropic-api-key.txt', '.credentials.json', 'auth.json', 'oauth_creds.json', 'google_accounts.json', 'api-token.txt', 'id_rsa', 'id_ed25519',
             'cap_sid', 'credentials', 'credentials.json', '.npmrc', '.pypirc', '.netrc'}
TEXT_STATUSES = ('text_indexed', 'partial_text')
# Generated or bulky text is catalogued by name and size only; its content is not memory.
GENERATED_EXT = ('.map', '.log', '.lock', '.tmp', '.obj', '.pdb', '.min.js', '.min.css', '.meta', '.import', '.md5', '.uid')
GENERATED_PARTS = {'dist', 'build', 'out', '.cache', 'cache', 'coverage', '.system_generated', 'remote_plugin_catalog', 'tool-results', 'worktrees', '.tmp', '.godot'}
GPU_LOCKS = {'global-production.lock', 'production.lock', 'gpu-owner.lock', 'gpu.lock'}
DIAGNOSTIC = ('\\.codex\\log\\', '\\.codex\\logs\\', '\\.codex\\traces\\', '\\.gemini\\antigravity\\logs\\', '\\appdata\\local\\hermes\\logs\\',
              '\\appdata\\local\\ollama\\server.log', '\\appdata\\local\\ollama\\app.log')
AGENT_HOMES = ('\\.codex\\', '\\.gemini\\', '\\appdata\\local\\hermes\\')
# Raise this when policy() or the lists above change: every file is then judged again once.
POLICY_VERSION = '3'
MAX_TEXT_BYTES = 2_000_000
PART, REACH = 65536, 4096
TOGETHER = 16  # neighbouring folders share one entry in `lists` and `names`
HEAVY = 'ʘ'  # stands before a word that carries weight in its part


def stamp():
    return datetime.now(timezone.utc).isoformat()


# ---- what may be read -------------------------------------------------------
_unity = {}


def technical(path):
    """Why a path is left out completely, or None. An ordinary folder named Library or build is not."""
    low = str(path).lower().replace('/', '\\')
    parts = low.split('\\')
    if TECHNICAL.intersection(parts):
        return 'Paket bağımlılığı, geliştirme ortamı veya teknik önbellek.'
    if os.path.splitext(parts[-1])[1] in WEIGHTS:
        return 'Yerel model ağırlığı; proje ve konuşma içeriği değildir.'
    if '\\.ollama\\models' in low or '\\appdata\\local\\ollama\\models' in low:
        return 'Ollama model deposu; konuşma geçmişi ayrı okunur.'
    for i, name in enumerate(parts):
        if name in ('library', 'temp', 'obj'):
            parent = '\\'.join(parts[:i]) or '\\'
            if parent not in _unity:
                _unity[parent] = os.path.isdir(parent + '\\assets') and os.path.isdir(parent + '\\projectsettings')
            if _unity[parent]:
                return 'Unity tarafından oluşturulan içe aktarma veya derleme önbelleği.'
    return None


def inside(low, folder):
    folder = str(folder).lower().rstrip('\\/')
    return low == folder or low.startswith(folder + '\\')


def policy(path, store, link=None, size=None):
    """The verdict on a file that needs no look inside, or None when its text may be indexed."""
    path = str(path)
    low = path.lower().replace('/', '\\')
    folder, _, name = low.rpartition('\\')
    ext = os.path.splitext(name)[1]
    if name in GPU_LOCKS:
        return 'generated_metadata', 'Çalışan üretim veya GPU işleminin kilit kaydı; içeriği hafızaya alınmaz.'
    if name in PROTECTED or name.startswith(('.env', 'oauth', 'auth.')) or ext in ('.pem', '.key', '.p12', '.pfx') or '\\.ssh\\' in low:
        return 'protected_metadata', 'Kimlik bilgisi kaynağı; içeriği hafızaya alınmaz.'
    if any(marker in low for marker in DIAGNOSTIC):
        return 'conversation_source', 'Ajan taşıma veya tanı kaydı; özel düşünce ve ham araç alanları dosya metni olarak açılmaz. Görünür mesajlar tanınan konuşma kaynaklarından okunur.'
    if os.path.islink(path) if link is None else link:
        target = os.path.realpath(path)
        if not any(inside(target.lower(), root) for root in ROOTS):
            return 'asset_metadata', 'Dosya bağlantısı belirtilen köklerin dışına gidiyor; hedef içeriği okunmadı. Hedef: ' + target
    if inside(low, store.base) or inside(low, Path(store.base).parent / 'backups'):
        return 'generated_metadata', 'GabiOS tanı, yedek veya indeks dosyası; kendi kendini yeniden içe aktarmaz.'
    talk = ext in ('.jsonl', '.ndjson') and any(word in low for word in ('session', 'transcript', 'history', 'conversation'))
    dump = ext == '.json' and ('request_dump' in name or any(home in low for home in AGENT_HOMES)
                               and any(part in low for part in ('\\chats\\', '\\conversations\\', '\\sessions\\', 'request_dump')))
    if talk or dump:
        return 'conversation_source', 'Görünür mesajlar konuşma arşivinde okunur. Taşıma ve özel düşünce alanları dosya metni olarak gösterilmez.'
    if 'ai hafıza' in low or 'ai hafiza' in low:
        return 'generated_metadata', 'GabiOS hafıza kasası veya arşivi; içeriği kayıtlar ve konuşmalar olarak ayrıca aranır.'
    if name.endswith(GENERATED_EXT):
        return 'generated_metadata', 'Üretilmiş veya tanı amaçlı metin (harita, günlük, kilit); adı ve boyutu kayıtlı, içeriği indekslenmedi.'
    if GENERATED_PARTS.intersection(folder.split('\\')):
        return 'generated_metadata', 'Derleme çıktısı veya önbellek klasörü; adı ve boyutu kayıtlı, içeriği indekslenmedi.'
    if ext in DOCUMENTS or ext in BINARY:
        return None
    if size is None:
        try:
            size = os.path.getsize(path)
        except OSError:
            size = 0
    if size > MAX_TEXT_BYTES:
        return 'generated_metadata', 'Çok büyük metin dosyası (2 MB üzeri); adı ve boyutu kayıtlı, içeriği indekslenmedi.'
    return None


# ---- reading ----------------------------------------------------------------
_space = re.compile(rb'\s')


def _edge(window):
    """Where a part begins behind its 64 KB mark: after the next space, else at the next whole character. No word is cut in two."""
    found = _space.search(window, 0, REACH)
    if found:
        return found.end()
    edge = 0
    while edge < min(4, len(window)) and window[edge] & 0xC0 == 0x80:
        edge += 1
    return edge


def _cut(window, number):
    """The text of a part out of the bytes from its mark to REACH behind the next one."""
    begin = _edge(window) if number else 0
    raw = window[begin:PART + _edge(window[PART:])] if len(window) > PART else window[begin:]
    try:
        return raw.decode('utf-8').removeprefix('\ufeff')
    except UnicodeDecodeError:
        return raw.decode('cp1254', 'replace')  # older Turkish Windows text


def _wide(data):
    text = data.decode('utf-16', 'replace')
    return [text[i:i + PART] for i in range(0, len(text), PART)]


def read_part(path, number):
    """One part of a text file, straight from the disk."""
    with open(path, 'rb') as raw:
        if raw.read(2) in (b'\xff\xfe', b'\xfe\xff'):
            raw.seek(0)
            parts = _wide(raw.read(2 * MAX_TEXT_BYTES))
            return parts[number] if number < len(parts) else ''
        raw.seek(number * PART)
        return _cut(raw.read(PART + REACH), number)


def _pages(path):
    from pypdf import PdfReader
    reader = PdfReader(path)
    texts = [page.extract_text() or '' for page in reader.pages]
    empty = [i + 1 for i, text in enumerate(texts) if not text.strip()]
    detail = f'{len(texts)} PDF sayfasının metin katmanı okundu; görsellere OCR uygulanmadı.'
    if empty:
        detail += f' {len(empty)} sayfada çıkarılabilir metin yok: ' + ', '.join(map(str, empty[:30])) + ('.' if len(empty) <= 30 else ', …')
    return 'partial_text', detail, texts


def _office(path):
    import xml.etree.ElementTree as ET
    texts, media, errors = [], 0, []
    with zipfile.ZipFile(path) as archive:
        for member in archive.namelist():
            if '/media/' in member and not member.endswith('/'):
                media += 1
            if not member.endswith('.xml') or member.startswith(('docProps/', '_rels/')):
                continue
            try:
                texts.append('\n'.join(x.text for x in ET.fromstring(archive.read(member)).iter() if x.text and x.text.strip()))
            except (ET.ParseError, OSError, zipfile.BadZipFile, RuntimeError) as error:
                errors.append(f'{member}: {type(error).__name__}: {error}')
    detail = f'{len(texts)} belge XML parçası okundu; {media} gömülü medya özgün belgede korunuyor.'
    if errors:
        detail += f' {len(errors)} parça okunamadı: ' + ' | '.join(errors[:8])[:1800]
    return 'partial_text' if media or errors else 'text_indexed', detail, texts


def read(path, name, size):
    """What a look inside says: status, detail and the texts of its parts."""
    ext = os.path.splitext(name.lower())[1]
    if not size:
        return 'empty_file', 'Boş dosya; içerik bulunmuyor.', []
    if ext in ('.db', '.sqlite', '.sqlite3'):
        return 'database_metadata', 'Tanınan konuşma tabloları ayrıca konuşma toplayıcısıyla okunur; diğer tabloların içeriği metne çevrilmedi.', []
    if ext == '.pdf':
        return _pages(path)
    if ext in DOCUMENTS:
        return _office(path)
    if ext in BINARY or name.lower().startswith('sha256-'):
        return 'asset_metadata', 'İkili dosya adı, türü, boyutu ve tarihi kayıtlı; içeriği metne çevrilmedi.', []
    with open(path, 'rb') as raw:
        data = raw.read(4096)
        wide = data.startswith((b'\xff\xfe', b'\xfe\xff'))
        if b'\x00' in data and not wide:
            return 'binary_metadata', 'İçerik ikili olarak saptandı; metne çevrilmedi.', []
        if ext not in TEXT and not wide:
            sample = data.decode('utf-8', 'ignore')
            if len(sample) < len(data) / 4 or sum(c.isprintable() or c in '\r\n\t' for c in sample) < .98 * len(sample):
                return 'asset_metadata', 'Bu dosya türü için içerik çözücü bulunmuyor.', []
        data += raw.read(2 * MAX_TEXT_BYTES)
    texts = _wide(data) if wide else [_cut(data[at:at + PART + REACH], at // PART) for at in range(0, len(data), PART)]
    return 'text_indexed', '', texts


# ---- the words of a part ----------------------------------------------------
_gaps = bytes(b if b > 127 or chr(b).isalnum() else 32 for b in range(256))
_word = re.compile(r'[^\W_]+')
_mixed = re.compile(r'\d[a-z]|[a-z]\d')
# Words that stand beside keys and passwords (core.redact); a part without them needs no closer look.
_beside = [(mark,) for mark in ('passw', 'secret', 'apikey', 'bearer', 'accesstoken', 'authtoken', ' sk ', ' akia', ' aiza', ' xox', ' glpat ', ' ghp ', ' gho ', ' ghu ', ' ghs ', ' ghr ')]
_beside += [('api ', ' key'), ('access ', ' token'), ('auth ', ' token'), ('github ', ' pat ')]


def _count(text):
    """How often each word occurs, in its plain form. Only the different words are folded, not the whole text."""
    count = Counter()
    for token, times in Counter(text.encode('utf-8', 'replace').lower().translate(_gaps).split()).items():
        if token.isascii():
            count[token.decode()] += times
        else:
            for word in _word.findall(fold(token.decode('utf-8', 'replace'))):
                count[word] += times
    return count


def index_words(text):
    """The words of a part, each once, and again with HEAVY where they stand out. Long rows of numbers and hash-like strings
    are left out: nobody looks for them, and they were most of the index."""
    count = _count(text)
    known = f" {' '.join(count)} "
    if any(all(mark in known for mark in marks) for marks in _beside):
        open_text = redact(text)
        count = count if open_text is text else _count(open_text)
    many = sum(count.values())
    numbers = [w for w in count if len(w) > 4 and w.isdigit()]
    if len(numbers) > 100:
        for word in numbers:
            del count[word]
    words = [w for w in count if len(w) < 16 or len(w) < 60 and not _mixed.search(w)]
    enough = max(2, many / 300)
    return ' '.join(words + [HEAVY + w for w in words if len(w) > 2 and count[w] > enough and not w.isdigit()])


# ---- the database -----------------------------------------------------------
def place():
    return Path(STORE.base) / 'files.sqlite'


def connect():
    db = sqlite3.connect(place(), timeout=30)
    db.execute('PRAGMA journal_size_limit=33554432')
    return db


def initialize():
    with closing(connect()) as db:
        db.executescript('''PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS folders(id INTEGER PRIMARY KEY, path TEXT NOT NULL UNIQUE, root TEXT NOT NULL, signature INTEGER);
            CREATE TABLE IF NOT EXISTS verdicts(id INTEGER PRIMARY KEY, status TEXT NOT NULL, detail TEXT NOT NULL, UNIQUE(status,detail));
            CREATE TABLE IF NOT EXISTS files(folder INTEGER NOT NULL, name TEXT NOT NULL, size INTEGER, changed INTEGER, verdict INTEGER,
                first INTEGER, parts INTEGER, PRIMARY KEY(folder,name)) WITHOUT ROWID;
            CREATE INDEX IF NOT EXISTS files_first ON files(first) WHERE first IS NOT NULL;
            CREATE TABLE IF NOT EXISTS pages(id INTEGER PRIMARY KEY, text BLOB);
            CREATE TABLE IF NOT EXISTS lists(id INTEGER PRIMARY KEY, names BLOB);
            CREATE TABLE IF NOT EXISTS issues(path TEXT, root TEXT, kind TEXT, detail TEXT, target TEXT, observed TEXT, PRIMARY KEY(path,kind));
            CREATE TABLE IF NOT EXISTS facts(key TEXT PRIMARY KEY, value TEXT);
            CREATE VIRTUAL TABLE IF NOT EXISTS texts USING fts5(words, content='', contentless_delete=1, detail=none, tokenize='unicode61');
            CREATE VIRTUAL TABLE IF NOT EXISTS names USING fts5(paths, content='', contentless_delete=1, detail=none, tokenize='trigram');''')


def compact_if_sparse(path, minimum=50_000_000):
    """SQLite keeps the space of deleted rows. Give it back once most of a derived index is empty."""
    with closing(sqlite3.connect(path, timeout=30)) as db:
        pages, free, size = (db.execute('PRAGMA ' + name).fetchone()[0] for name in ('page_count', 'freelist_count', 'page_size'))
        if free * size < minimum or free * 2 < pages:
            return 0
        try:
            db.execute('VACUUM')
            db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        except sqlite3.OperationalError:
            return 0  # busy or short on disk; the next run tries again
        return free * size


# ---- the walk ---------------------------------------------------------------
_links = (stat.IO_REPARSE_TAG_SYMLINK, stat.IO_REPARSE_TAG_MOUNT_POINT)


def listing(path):
    """Files as (name, size, changed, link) and folders as (name, link). Sizes and times come with the listing itself."""
    files, folders = [], []
    with os.scandir(path) as found:
        for entry in found:
            name, info = entry.name, entry.stat(follow_symlinks=False)
            link = bool(info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT) and info.st_reparse_tag in _links
            if info.st_file_attributes & stat.FILE_ATTRIBUTE_DIRECTORY:
                folders.append((name, link))
                continue
            if link:
                try:
                    info = os.stat(entry.path)
                except OSError:
                    pass  # leads nowhere; the entry itself is catalogued
            if os.path.splitext(name)[1].lower() not in WEIGHTS and (name.isascii() or name.encode('utf-8', 'ignore').decode() == name):
                files.append((name, info.st_size, info.st_mtime_ns, link))
    return files, folders


class Walk:
    """One pass over the roots, or over the folders in which something changed. A folder whose listing is the same as last time
    costs the listing and nothing else."""

    def __init__(self, db, store, roots):
        self.db, self.store, self.roots = db, store, roots
        self.verdicts = {(status, detail): ident for ident, status, detail in db.execute('SELECT id,status,detail FROM verdicts')}
        judged = db.execute("SELECT value FROM facts WHERE key='policy'").fetchone()
        self.judged = bool(judged) and judged[0] == POLICY_VERSION
        last = db.execute('SELECT first+parts FROM files WHERE first IS NOT NULL ORDER BY first DESC LIMIT 1').fetchone()
        self.row = last[0] if last else 1
        self.folder = 1 + (db.execute('SELECT max(id) FROM folders').fetchone()[0] or 0)
        self.seen, self.regroup, self.tally = set(), set(), Counter()  # tally: how many files more or less have a verdict
        self.todo, self.signatures, self.weight, self.read = [], {}, 0, 0

    def issue(self, path, root, kind, detail, target=''):
        self.db.execute('INSERT OR REPLACE INTO issues VALUES(?,?,?,?,?,?)', (str(path), str(root), kind, str(detail)[:2000], target, stamp()))
        if kind != 'linked_directory':
            STATE['last_error'] = str(detail)[:500]

    def everything(self):
        for root in self.roots:
            self.db.execute('DELETE FROM issues WHERE root=?', (root,))
            summary = {'path': root, 'files': 0, 'skipped_technical_directories': 0, 'errors': 0, 'exists': os.path.isdir(root)}
            STATE['roots'].append(summary)
            if not summary['exists']:
                summary['errors'] = 1
                self.issue(root, root, 'missing_root', 'Çalışma kökü bulunmuyor veya okunamıyor.')
                continue
            self.walk(root, root, summary)
            self.look()
            if not summary['errors']:
                # Folders that disappeared leave the catalog after a complete walk.
                for ident, path in self.below(root):
                    if path not in self.seen:
                        self.drop(ident)
            self.db.commit()
        for ident, in self.db.execute(f"SELECT id FROM folders WHERE root NOT IN ({','.join('?' * len(self.roots))})", self.roots).fetchall():
            self.drop(ident)
        self.names()
        if self.read > 20_000:
            self.db.execute("INSERT INTO texts(texts) VALUES('optimize')")
        self.db.commit()

    def changed(self, folders):
        """Look again at these folders. Folders that are new in them are walked, and those that are gone leave the catalog."""
        for path in sorted(folders):
            root = next((root for root in self.roots if path == root or path.startswith(root + '\\')), None)
            if not root or technical(path) or inside(path.lower(), self.store.base):
                continue
            while path != root and not self.db.execute('SELECT 1 FROM folders WHERE path=?', (path,)).fetchone():
                path = os.path.dirname(path)  # not known: the folder above it decides whether it belongs here
            if path not in self.seen:
                self.walk(path, root, Counter(), again=True)
        self.look()

    def below(self, path, limit=-1):
        """A folder and those below it, as far as they are known: only folders with files are."""
        return self.db.execute("SELECT id,path FROM folders WHERE path=?1 OR path>?1||'\\' AND path<?1||']' LIMIT ?2", (path, limit)).fetchall()

    def walk(self, start, root, summary, again=False):
        """Go through a folder and all below it, or `again` through a known folder and only what is new below it."""
        waiting = [start]
        while waiting:
            path = waiting.pop()
            breathe()
            if again:
                self.db.execute("DELETE FROM issues WHERE path=?1 OR path>?1||'\\' AND path<?1||']' AND instr(substr(path,length(?1)+2),'\\')=0", (path,))
            try:
                files, folders = listing(path)
            except OSError as error:
                if not (again and isinstance(error, FileNotFoundError)):  # then the folder above it is among the changed ones
                    summary['errors'] += 1
                    self.issue(path, root, 'unreadable_directory', error)
                continue
            names = {name.lower() for name, _ in folders}
            left_out = TECHNICAL | {'library', 'temp', 'obj'} if {'assets', 'projectsettings'} <= names else TECHNICAL
            for name, link in reversed(folders):
                child = path + '\\' + name
                if link:
                    self.issue(child, root, 'linked_directory', 'Bağlantı hedefi ayrı kaydedildi; bu yol üzerinden içerik yeniden taranmadı.', os.path.realpath(child))
                elif name.lower() in left_out or name.lower() == 'models' and technical(child):
                    summary['skipped_technical_directories'] += 1
                elif child not in self.seen and not (again and self.below(child, 1)):  # a root can lie inside another root
                    waiting.append(child)
            if again:
                here = {name for name, link in folders if not link}
                for ident, known in self.below(path):
                    if known != path and known[len(path) + 1:].split('\\', 1)[0] not in here:
                        self.drop(ident)
            self.files(path, root, files)
            if self.weight > 20_000_000 or len(self.signatures) > 500:
                self.look()
            summary['files'] += len(files)

    def files(self, path, root, entries):
        """Compare a folder with what is known of it; new and changed files wait in `todo`."""
        ident, before = self.db.execute('SELECT id,signature FROM folders WHERE path=?', (path,)).fetchone() or (None, None)
        self.seen.add(path)
        listed = '\n'.join([POLICY_VERSION, *(f'{name}\t{size}\t{changed}' for name, size, changed, _ in entries)])
        signature = int.from_bytes(hashlib.blake2b(listed.encode('utf-8'), digest_size=8).digest(), 'little', signed=True)
        if signature == before or not entries and ident is None:
            return
        if ident is None:
            ident, self.folder = self.folder, self.folder + 1
            self.db.execute('INSERT INTO folders VALUES(?,?,?,NULL)', (ident, path, root))
        rows = {row[0]: row[1:] for row in self.db.execute('SELECT name,size,changed,verdict,first,parts FROM files WHERE folder=?', (ident,))}
        for name, size, changed, link in entries:
            row = rows.pop(name, None)
            if row is None:
                self.regroup.add(ident // TOGETHER)
            if not row or row[:2] != (size, changed) or not self.judged:
                self.todo.append((ident, path, name, size, changed, link, row))
                self.weight += min(size, MAX_TEXT_BYTES)
        for name, row in rows.items():
            self.forget(row)
            self.db.execute('DELETE FROM files WHERE folder=? AND name=?', (ident, name))
            self.regroup.add(ident // TOGETHER)
        self.signatures[ident] = signature

    def look(self):
        """Look into the waiting files and index their words. Opening one is mostly waiting (the virus scanner reads it first), so several are opened at once."""
        todo, self.todo, self.weight = self.todo, [], 0
        with ThreadPoolExecutor(8, 'file-reader') as readers:
            for (folder, path, name, size, changed, link, row), (status, detail, texts, done) in zip(todo, readers.map(self.judge, todo)):
                breathe()
                self.forget(row)
                if status == 'error':
                    self.issue(path + '\\' + name, next(root for root in self.roots if inside(path.lower(), root)), 'file_read_error', detail)
                kept = os.path.splitext(name.lower())[1] in DOCUMENTS
                for number, text in enumerate(texts):
                    self.db.execute('INSERT INTO texts(rowid,words) VALUES(?,?)', (self.row + number, index_words(text)))
                    if kept:
                        self.db.execute('INSERT OR REPLACE INTO pages VALUES(?,?)', (self.row + number, zlib.compress(redact(text).encode('utf-8', 'replace'))))
                verdict = self.verdict(status, detail)
                self.tally[verdict] += 1
                self.db.execute('INSERT OR REPLACE INTO files VALUES(?,?,?,?,?,?,?)',
                                (folder, name, size, changed if done else -1, verdict, self.row if texts else None, len(texts) or None))
                self.row += len(texts)
                self.read += bool(texts)
                if not done:
                    self.signatures[folder] = None  # tried again next time
        self.names()
        self.db.executemany('UPDATE folders SET signature=? WHERE id=?', [(signature, ident) for ident, signature in self.signatures.items()])
        self.signatures = {}
        self.db.commit()  # a walk that is cut short goes on from here

    def judge(self, entry):
        """(status, detail, texts of its parts, whether that is final) for one file."""
        _, folder, name, size, changed, link, _ = entry
        path = folder + '\\' + name
        try:
            verdict = policy(path, self.store, link, size)
            if verdict:
                return *verdict, [], True
            breathe()
            found = read(path, name, size)
            now = os.stat(path)
            return *found, link or (now.st_size, now.st_mtime_ns) == (size, changed)  # it may have been written meanwhile
        except OSError as error:
            return 'error', f'{type(error).__name__}: {error.strerror or error}', [], False
        except Exception as error:  # a damaged document stays as it is until it changes
            return 'error', f'{type(error).__name__}: {error}'[:300], [], True

    def verdict(self, status, detail):
        key = (status, detail)
        if key not in self.verdicts:
            self.verdicts[key] = self.db.execute('INSERT INTO verdicts(status,detail) VALUES(?,?)', key).lastrowid
        return self.verdicts[key]

    def forget(self, row):
        """An earlier version of a file no longer counts, and its words leave the index; `row` ends with its verdict, first part and their number."""
        if row:
            verdict, first, parts = row[-3:]
            self.tally[verdict] -= 1
            if first is not None:
                self.db.execute('DELETE FROM texts WHERE rowid BETWEEN ? AND ?', (first, first + parts - 1))
                self.db.execute('DELETE FROM pages WHERE id BETWEEN ? AND ?', (first, first + parts - 1))

    def drop(self, ident):
        for row in self.db.execute('SELECT verdict,first,parts FROM files WHERE folder=?', (ident,)).fetchall():
            self.forget(row)
        self.db.execute('DELETE FROM files WHERE folder=?', (ident,))
        self.db.execute('DELETE FROM folders WHERE id=?', (ident,))
        self.regroup.add(ident // TOGETHER)

    def names(self):
        """Write down again which names stand in the groups of folders that changed."""
        for group in sorted(self.regroup):
            breathe()
            folders = [(ident, fold('\n'.join([path, *(name for name, in self.db.execute('SELECT name FROM files WHERE folder=? ORDER BY name', (ident,)))])))
                       for ident, path in self.db.execute('SELECT id,path FROM folders WHERE id BETWEEN ? AND ? ORDER BY id', (group * TOGETHER, group * TOGETHER + TOGETHER - 1))]
            self.db.execute('DELETE FROM names WHERE rowid=?', (group,))
            self.db.execute('DELETE FROM lists WHERE id=?', (group,))
            if folders:
                self.db.execute('INSERT INTO names(rowid,paths) VALUES(?,?)', (group, '\n'.join(text for _, text in folders)))
                self.db.execute('INSERT INTO lists VALUES(?,?)', (group, zlib.compress('\n\n'.join(f'{ident}\n{text}' for ident, text in folders).encode('utf-8', 'replace'))))
        self.regroup.clear()


def remove_predecessors():
    """The two databases this one replaced are only in the way once it is complete."""
    for old in ('file-catalog.sqlite', 'unified-search.sqlite'):
        for rest in ('', '-wal', '-shm'):
            try:
                place().with_name(old + rest).unlink(missing_ok=True)
            except OSError:
                pass  # still open somewhere; the next walk tries again


def scan_inventory(store, roots=None):
    """Walk through all roots; whether that went well."""
    STATE.update(running=True, files=0, errors=0, roots=[], started=stamp(), finished=None, last_error=None)
    store.changed('catalog')
    try:
        with closing(connect()) as db:
            roots = [str(r).rstrip('\\/') for r in roots or ROOTS]
            Walk(db, store, roots).everything()
            counts = dict(db.execute('SELECT v.status,sum(n) FROM (SELECT verdict,count(*) n FROM files GROUP BY verdict) JOIN verdicts v ON v.id=verdict GROUP BY v.status'))
            STATE.update(files=sum(r['files'] for r in STATE['roots']), excluded_technical=sum(r['skipped_technical_directories'] for r in STATE['roots']))
            settle(db, counts, policy=POLICY_VERSION, roots=json.dumps(roots), walked=str(time.time()))
        remove_predecessors()
        compact_if_sparse(place())
        return True
    except Exception as error:
        LOG.exception('file catalog failed')
        STATE['last_error'] = f'{type(error).__name__}: {error}'[:500]
        STATE['errors'] += 1
    finally:
        STATE.update(running=False, finished=stamp())
        store.changed('catalog')


def refresh(store, folders):
    """Bring the catalog up to date where something changed."""
    with closing(connect()) as db:
        walk = Walk(db, store, [str(r).rstrip('\\/') for r in ROOTS])
        walk.changed(folders)
        counts, status = Counter(STATE['counts']), {ident: key[0] for key, ident in walk.verdicts.items()}
        for verdict, more in walk.tally.items():
            counts[status[verdict]] += more
        settle(db, dict(+counts))
    store.changed('catalog')


def settle(db, counts, **facts):
    errors, = db.execute("SELECT count(*) FROM issues WHERE kind<>'linked_directory'").fetchone()
    STATE.update(counts=counts, scoped_files=sum(counts.values()), text_indexed=counts.get('text_indexed', 0), partial_text=counts.get('partial_text', 0),
                 errors=errors, last_error=STATE['last_error'] if errors else None, finished=stamp())
    db.executemany('INSERT OR REPLACE INTO facts VALUES(?,?)', [*facts.items(), ('state', json.dumps({**STATE, 'running': False}, ensure_ascii=False))])
    db.commit()


def setup(store, start_worker=True):
    global STORE, _worker
    STORE = store
    initialize()
    with closing(connect()) as db:
        old = db.execute("SELECT value FROM facts WHERE key='state'").fetchone()
    if old:
        STATE.update(json.loads(old[0]))
    if start_worker and not (_worker and _worker.is_alive()):
        _worker = threading.Thread(target=keep, args=(store,), name='file-catalog', daemon=True)
        _worker.start()


def keep(store):
    """The change journal names the folders to look at. Everything is walked after a change of the rules, once a day, and when the journal has a gap."""
    with closing(connect()) as db:
        facts = dict(db.execute('SELECT key,value FROM facts'))
    journal = Journal(ROOTS, json.loads(facts.get('journal', '{}')), files=False)
    rules = POLICY_VERSION, json.dumps([str(r).rstrip('\\/') for r in ROOTS])
    walked = float(facts.get('walked', 0)) if (facts.get('policy'), facts.get('roots')) == rules else 0
    unsure = False  # may a change have been missed
    time.sleep(30)  # a fresh start belongs to the pages being opened
    while True:
        changes = journal.read()
        unsure |= changes is None
        try:
            if time.time() - walked > (6 * EVERY if unsure else DAY):
                walked, unsure = time.time(), not scan_inventory(store)
            elif changes:
                refresh(store, {folder for folder, _ in changes})
            if not unsure:  # a later start goes on from here
                with closing(connect()) as db:
                    db.execute("INSERT OR REPLACE INTO facts VALUES('journal',?)", (json.dumps(journal.mark),))
                    db.commit()
        except Exception:
            LOG.exception('file catalog failed')
            unsure = True
        time.sleep(EVERY)


# ---- finding ----------------------------------------------------------------
COLUMNS = 'd.path folder,d.root,f.name,f.size,f.changed,v.status,v.detail,f.first,f.parts'
FROM = 'files f JOIN folders d ON d.id=f.folder JOIN verdicts v ON v.id=f.verdict'


def shown(row):
    """A catalog row as the interface and the agents know it."""
    detail = row['detail'] or f"{row['parts'] or 0} parçalık metin; kelimeleri aranabilir, içeriği dosyanın kendisinden okunur."
    return {'path': row['folder'] + '\\' + row['name'], 'root': row['root'], 'size': row['size'], 'modified': max(row['changed'], 0) / 1e9,
            'extension': os.path.splitext(row['name'])[1].lower(), 'status': row['status'], 'detail': detail}


def reader():
    return STORE.reader('files.sqlite')


def _known(store, sql, *args):
    try:
        return store.reader('files.sqlite').execute(sql, args).fetchall()
    except sqlite3.OperationalError:
        return []  # there is no catalog yet


def listed(store, root):
    """What is known of a root: the number of its files, and those with an ending that a transcript can have."""
    joined, kinds = 'FROM folders d JOIN files f ON f.folder=d.id WHERE d.root=?', ' OR '.join(f"f.name LIKE '%{ext}'" for ext in ('.jsonl', '.json', '.db', '.sqlite', '.md'))
    return (sum(count for count, in _known(store, 'SELECT count(*) ' + joined, root)),
            [folder + '\\' + name for folder, name in _known(store, f'SELECT d.path,f.name {joined} AND ({kinds})', root)])


def activity(store, folder):
    """(path, number of files, time of the newest change in ns) of a folder and of each one below it."""
    return _known(store, "SELECT d.path,count(*),max(f.changed) FROM folders d CROSS JOIN files f ON f.folder=d.id WHERE d.path>=?1 AND d.path<?1||']' "
                         "AND substr(d.path||'\\',length(?1)+1,1)='\\' GROUP BY d.path", str(folder))


def _folders(db, pieces):
    """(id, path, names) of the folders that may have all these pieces in their path or names, newest first; both in their plain form."""
    three = {piece[i:i + 3] for piece in pieces for i in range(len(piece) - 2)}
    match = ' '.join('"' + t.replace('"', '""') + '"' for t in sorted(three))
    for packed, in db.execute(f"SELECT names FROM lists {'WHERE id IN (SELECT rowid FROM names WHERE names MATCH ?)' if three else ''} ORDER BY id DESC", (match,) if three else ()):
        text = zlib.decompress(packed).decode('utf-8')
        if all(piece in text for piece in pieces):
            for folder in reversed(text.split('\n\n')):
                ident, path, *names = folder.split('\n', 2)
                yield int(ident), path, names[0] if names else ''


def _rows(db, folder, places):
    """The files at these places of a folder's list of names."""
    names = [name for name, in db.execute('SELECT name FROM files WHERE folder=? ORDER BY name', (folder,))]
    found = (db.execute(f'SELECT {COLUMNS} FROM {FROM} WHERE f.folder=? AND f.name=?', (folder, names[place])).fetchone() for place in places if place < len(names))
    return [row for row in found if row]


def catalog(query='', status='', offset=0, limit=40):
    limit, offset, db, state = max(1, min(100, limit)), max(0, offset), reader(), dict(STATE)
    counts = state.pop('counts', None) or {}
    if query:
        needle, found = fold(query).replace('/', '\\'), []
        above, slash, below = needle.rpartition('\\')
        for folder, path, names in _folders(db, [piece for piece in needle.split('\\') if piece]):
            if needle in path:
                places = range(names.count('\n') + bool(names))
            elif slash:  # "klasör\\dosya"
                places = [n for n, name in enumerate(names.split('\n')) if name.startswith(below)] if names and path.endswith(above) else []
            else:
                places = [n for n, name in enumerate(names.split('\n')) if needle in name] if needle in names else []
            if status and places:
                fitting = {n for n, (has,) in enumerate(db.execute('SELECT v.status FROM files f JOIN verdicts v ON v.id=f.verdict WHERE f.folder=? ORDER BY f.name', (folder,))) if has == status}
                places = [n for n in places if n in fitting]
            if places:
                found.append((path, folder, places))
        found.sort()
        total, rows, skip = sum(len(places) for _, _, places in found), [], offset
        for _, folder, places in found:
            rows += _rows(db, folder, places[skip:skip + limit - len(rows)]) if skip < len(places) else []
            skip = max(0, skip - len(places))
            if len(rows) == limit:
                break
    else:
        total = counts.get(status, 0) if status else sum(counts.values())
        where, args = (' WHERE v.status=?', (status,)) if status else ('', ())
        rows = db.execute(f'SELECT {COLUMNS} FROM folders d CROSS JOIN files f ON f.folder=d.id JOIN verdicts v ON v.id=f.verdict{where} ORDER BY d.path,f.name LIMIT ? OFFSET ?',
                          (*args, limit, offset)).fetchall()
    issues = [dict(r) for r in db.execute("SELECT path,root,kind,detail,target,observed FROM issues WHERE kind<>'linked_directory' ORDER BY path LIMIT 200")]
    return {'state': state, 'counts': counts, 'total': total, 'items': [shown(r) for r in rows if r], 'issues': issues, 'offset': offset, 'limit': limit,
            'scope': 'AI geçmişleri ve belirtilen çalışma köklerindeki kullanıcı içerikleri; teknik bağımlılık ve önbellekler hariç.', 'refresh_interval_seconds': EVERY}


def using(words, limit=200):
    """Parts of files that use all these words, as (row, part, heavy), newest first; the ones where they stand out come before the rest."""
    db, seen, found = reader(), set(), []
    for mark in (HEAVY, ''):
        match = ' AND '.join(f'"{mark}{word}"' + '*' * (len(word) > 2) for word in words)  # two letters begin too many words
        for ident, in db.execute('SELECT rowid FROM texts WHERE texts MATCH ? ORDER BY rowid DESC LIMIT ?', (match, limit)).fetchall():
            if ident in seen:
                continue
            seen.add(ident)
            row = db.execute(f'SELECT {COLUMNS} FROM {FROM} WHERE f.first<=? ORDER BY f.first DESC LIMIT 1', (ident,)).fetchone()
            if row and ident < row['first'] + row['parts']:
                found.append((row, ident - row['first'], bool(mark)))
    return found


def _begins(text, word):
    """Where a word of the text begins with this one."""
    at = text.find(word)
    while at >= 0:
        if not at or not text[at - 1].isalnum():
            yield at
        at = text.find(word, at + 1)


def called(words, limit=60):
    """Files whose path has all these words, as (row, words in the name itself): names first, then what only lies in such a folder."""
    db, named, below = reader(), [], []
    for folder, path, names in _folders(db, words):
        missing = [word for word in words if not any(True for _ in _begins(path, word))]
        lead, seen = max(missing or words, key=len), -2
        for at in _begins(names, lead):
            line = names.rfind('\n', 0, at)
            if line != seen:
                seen, end = line, names.find('\n', at)
                name = names[line + 1:end if end >= 0 else len(names)]
                have = {word for word in words if any(True for _ in _begins(name, word))}
                if have.issuperset(missing):
                    named.append((-len(have), len(name), folder, line + 1, names))
        if not missing and seen == -2 and names and len(below) < limit:
            below += [(0, 0, folder, 0, ''), (0, 0, folder, 1, '\n')]  # a folder with that name: two of its files are enough
        if len(named) >= 4 * limit:
            break
    best = sorted(named)[:limit]
    return [(row, -hits) for hits, _, folder, start, names in best + below[:limit - len(best)] for row in _rows(db, folder, [names.count('\n', 0, start)])]


def part_text(row, number):
    """The text of one part as it stands in the file, secrets included; '' when the file is gone or locked."""
    if os.path.splitext(row['name'].lower())[1] in DOCUMENTS:
        kept = reader().execute('SELECT text FROM pages WHERE id=?', (row['first'] + number,)).fetchone()
        return zlib.decompress(kept[0]).decode('utf-8') if kept else ''
    try:
        return read_part(row['folder'] + '\\' + row['name'], number)
    except OSError:
        return ''


@router.get('/api/file-catalog')
def catalog_answer(query: str = '', status: str = '', offset: int = 0, limit: int = 40):
    return answer(STORE, ('file-catalog', query, status, offset, limit), ('catalog',), lambda: catalog(query, status, offset, limit))


@router.get('/api/file-content')
def file_content(path: str, chunk: int = 0):
    folder, _, name = path.rpartition('\\')
    row = reader().execute(f'SELECT {COLUMNS} FROM {FROM} WHERE d.path=? AND f.name=?', (folder, name)).fetchone()
    if not row or row['status'] not in TEXT_STATUSES or technical(path) or policy(path, STORE):
        raise HTTPException(404, 'Bu dosyada gösterilebilir metin içeriği yok; işleme durumu envanterde görünür.')
    chunk = max(0, chunk)
    if chunk >= (row['parts'] or 0):
        raise HTTPException(404, 'Bu dosyada böyle bir parça yok.')
    if not os.path.exists(path):
        raise HTTPException(404, 'Dosya artık bu konumda değil; bir sonraki taramada katalogdan çıkar.')
    return {'path': path, 'chunk': chunk, 'chunks': row['parts'], 'status': row['status'], 'detail': shown(row)['detail'], 'text': redact(part_text(row, chunk))}

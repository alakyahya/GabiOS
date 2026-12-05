"""Keeps the project list in step with the workspace folder, without being told.

Every top-level folder in GabiWorkspace is a project. A folder without project files
of its own that holds several project folders (for example "Sesli Kitaplar" or
"Web Siteleri") is a group: its children become the projects. New folders become
project entries automatically; file activity is kept in a separate table so the
regular scans never add record revisions.
"""
import hashlib
import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter
from .core import now
from .paths import home,workspace

router = APIRouter(prefix='/api/v3/projects')
STORE = None
WORKSPACE = Path(workspace())
MARKERS = {'package.json', 'project.godot', 'pyproject.toml', 'requirements.txt', 'cargo.toml', 'go.mod', 'index.html',
           'readme.md', 'readme.txt', 'agents.md', 'claude.md', 'composer.json'}
SKIP_TOP = {'ai hafıza', 'ai hafiza'}
TECHNICAL = {'node_modules', '.git', '.venv', 'venv', '__pycache__', 'dist', 'build', 'out', '.next', '.godot', '.vercel', '.wrangler',
             'library', 'temp', 'obj', 'bin', '.cache', 'site-packages', 'backups', 'data', '.claude', '.agents', '.openai', '.vscode'}
STATE = {'running': False, 'last_run': None, 'created': 0, 'folders': 0, 'error': None}
INTERVAL = 30 * 60


def setup(store):
    global STORE
    STORE = store
    with store.lock:
        store.db.execute('''CREATE TABLE IF NOT EXISTS project_folders(
            path TEXT PRIMARY KEY, name TEXT, group_name TEXT DEFAULT '', project_id TEXT, last_activity TEXT,
            files INTEGER DEFAULT 0, missing INTEGER DEFAULT 0, scanned_at TEXT)''')
        store.db.commit()
    threading.Thread(target=worker, name='project-scan', daemon=True).start()


def has_marker(folder):
    try:
        names = {p.name.lower() for p in folder.iterdir()}
    except OSError:
        return False
    return bool(names & MARKERS) or any(n.endswith(('.sln', '.csproj', '.uproject')) for n in names)


KNOWN_GROUPS = {'sesli kitaplar', 'web siteleri'}


def groups_config():
    """Group folders: the known ones plus any listed by the user in data/project-groups.json."""
    names = set(KNOWN_GROUPS)
    try:
        names |= {str(n).casefold() for n in json.loads((STORE.base / 'project-groups.json').read_text(encoding='utf-8'))}
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    return names


def alias_name(name):
    from .core import ALIASES
    low = name.casefold()
    return next((project for needle, project in ALIASES if low == needle), name)


def candidates():
    """Return (name, path, group) for every project folder in the workspace."""
    found = []
    if not WORKSPACE.is_dir():
        return found
    groups = groups_config() if STORE is not None else set(KNOWN_GROUPS)
    for top in sorted(WORKSPACE.iterdir(), key=lambda p: p.name.lower()):
        if not top.is_dir() or top.name.startswith('.') or top.name.lower() in SKIP_TOP:
            continue
        if has_marker(top):
            found.append((alias_name(top.name), top, ''))
            continue
        children = [c for c in top.iterdir() if c.is_dir() and not c.name.startswith(('.', '_')) and c.name.lower() not in TECHNICAL]
        # A folder is a group when it is known as one, or when at least three project folders sit inside it.
        if top.name.casefold() in groups:
            found += [(alias_name(c.name), c, top.name) for c in children]
        elif sum(has_marker(c) for c in children) >= 3:
            found += [(alias_name(c.name), c, top.name) for c in children if has_marker(c)]
        else:
            found.append((alias_name(top.name), top, ''))
    return found


def activity(folder, limit=6000):
    """Most recent change among the folder's own files, skipping dependencies and build output."""
    latest = 0.0
    count = 0
    for base, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d.lower() not in TECHNICAL and not d.startswith('.')]
        depth = Path(base).relative_to(folder).parts
        if len(depth) >= 4:
            dirs[:] = []
        for name in files:
            count += 1
            try:
                latest = max(latest, os.stat(os.path.join(base, name)).st_mtime)
            except OSError:
                pass
            if count >= limit:
                return latest, count
    return latest, count


def registered():
    names = {}
    for n in STORE.summary_notes(reader=True):
        if n.get('entity_type') != 'project':
            continue
        props = n.get('properties') or {}
        for name in [n['title'], n.get('project', ''), *props.get('aliases', [])]:
            if name:
                names[name.casefold()] = n
        if props.get('folder'):
            names[str(props['folder']).casefold()] = n
    return names


def scan():
    STATE.update(running=True, error=None)
    created = 0
    try:
        found = candidates()
        known = registered()
        seen = set()
        for name, path, group in found:
            seen.add(str(path))
            project = known.get(str(path).casefold()) or known.get(name.casefold())
            if project is None:
                identifier = 'WS-PROJECT-' + hashlib.sha256(name.encode('utf-8')).hexdigest()[:16]
                if STORE.db.execute('select 1 from notes where id=?', (identifier,)).fetchone():
                    project = STORE.note(identifier)
                else:
                    stamp = now()
                    project = STORE.put_note({
                        'id': identifier, 'title': name, 'body': '', 'project': name, 'scope': name, 'status': 'Taslak', 'kind': 'Proje',
                        'entity_type': 'project', 'createdAt': stamp, 'source': 'GabiOS · workspace klasörü',
                        'properties': {'purpose': '', 'state': 'unknown', 'next_step': '', 'blocker': '', 'aliases': [], 'origin': 'workspace_folder',
                                       'folder': str(path), 'group': group},
                        'history': [{'text': f'Workspace klasöründe bulundu: {path}', 'time': stamp}]}, actor='system')
                    created += 1
                    known[name.casefold()] = project
            elif not (project.get('properties') or {}).get('folder'):
                # Link the folder once; later scans only touch the activity table.
                current = STORE.note(project['id'])
                props = {**(current.get('properties') or {}), 'folder': str(path), 'group': group}
                STORE.put_note({'id': current['id'], 'properties': props}, expected=current.get('revision', 1), actor='system')
            latest, files = activity(path)
            with STORE.lock:
                STORE.db.execute('''INSERT INTO project_folders(path,name,group_name,project_id,last_activity,files,missing,scanned_at) VALUES(?,?,?,?,?,?,0,?)
                    ON CONFLICT(path) DO UPDATE SET name=excluded.name,group_name=excluded.group_name,project_id=excluded.project_id,
                    last_activity=excluded.last_activity,files=excluded.files,missing=0,scanned_at=excluded.scanned_at''',
                    (str(path), name, group, project['id'], datetime.fromtimestamp(latest, tz=timezone.utc).isoformat() if latest else None, files, now()))
                STORE.db.commit()
        with STORE.lock:
            for (path,) in STORE.db.execute('SELECT path FROM project_folders WHERE missing=0').fetchall():
                if path not in seen:
                    STORE.db.execute('UPDATE project_folders SET missing=1,scanned_at=? WHERE path=?', (now(), path))
            STORE.db.commit()
        from . import core
        core.PROJECT_GROUPS = {g for _, _, g in found if g}
        if core.PROJECT_GROUPS:
            with STORE.lock:
                marks = ','.join('?' * len(core.PROJECT_GROUPS))
                rows = STORE.db.execute(f'SELECT hash,cwd,title FROM conversations WHERE project IN ({marks})', tuple(core.PROJECT_GROUPS)).fetchall()
                for row in rows:
                    guess = core.project_for({'cwd': row['cwd'] or '', 'title': row['title'] or ''})
                    if guess not in core.PROJECT_GROUPS and guess != 'Genel':
                        STORE.db.execute('UPDATE conversations SET project=? WHERE hash=?', (guess, row['hash']))
                STORE.db.commit()
        STATE.update(last_run=now(), created=created, folders=len(found))
        if created:
            STORE.event('projects_discovered', {'created': created})
            # New projects get their cards filled right away rather than at the next steward round.
            from . import steward
            steward._wake.set()
        STORE.revision += 1
        return {'folders': len(found), 'created': created}
    except Exception as error:  # noqa: BLE001 - a broken folder must not stop later scans
        STATE['error'] = str(error)[:300]
        return {'error': STATE['error']}
    finally:
        STATE['running'] = False


def worker():
    time.sleep(20)
    while True:
        scan()
        time.sleep(INTERVAL)


def folders():
    rows = STORE.reader().execute('SELECT * FROM project_folders').fetchall()
    return {r['project_id']: dict(r) for r in rows}


@router.post('/scan')
def scan_now():
    if STATE['running']:
        return {'running': True}
    return scan()


@router.get('/scan')
def scan_state():
    return {**STATE, 'interval_minutes': INTERVAL // 60, 'workspace': str(WORKSPACE)}

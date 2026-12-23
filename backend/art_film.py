"""Every finished drawing as a short film.

A moving SVG is painted anew for every frame the screen shows, which costs a large share of a processor core for one
picture and more than two cores for a month of them. So each drawing is played once, frame by frame, in a hidden browser
on this computer (the page /film, src/film/), and kept as files the interface shows for next to nothing:

    data/day-art/<day>-r<revision>.webm        for the day's page, 1200x800
    data/day-art/<day>-r<revision>.mini.webm   for the calendar, 480x320
    data/day-art/<day>-r<revision>.webp        a still, the first frame of both

The SVG in the database stays the original. Without Chrome, Edge or Brave the interface shows the SVG itself.
"""
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from starlette.concurrency import run_in_threadpool

LOG = logging.getLogger('gabios')
router = APIRouter(prefix='/api/day-art/films')
STORE = None
KINDS = {'still': ('webp', b'RIFF', 'image/webp'), 'mini': ('mini.webm', b'\x1aE\xdf\xa3', 'video/webm'), 'film': ('webm', b'\x1aE\xdf\xa3', 'video/webm')}
LARGEST = 12_000_000
STALLED_SECONDS = 90
PAGE = 'http://127.0.0.1:8790/film'
STATE = {'running': False, 'last_error': None}
_files = set()    # names in the folder; this process is its only writer
_failed = set()   # not tried again before the next start
_job = {'name': None, 'at': 0.0}
_wake = threading.Event()


def folder():
    return STORE.base / 'day-art'


def setup(store):
    global STORE
    STORE = store
    folder().mkdir(parents=True, exist_ok=True)
    _files.clear()
    _files.update(p.name for p in folder().iterdir() if not p.name.endswith('.tmp'))
    _failed.clear()
    threading.Thread(target=worker, name='day-art-films', daemon=True).start()


def addresses(day, revision):
    """The files that exist for this revision of a drawing: {still, mini, film}, each an address or None."""
    stem = f'{day}-r{revision}'
    return {kind: f'/api/day-art/films/{stem}.{ending}' if f'{stem}.{ending}' in _files else None for kind, (ending, _, _) in KINDS.items()}


def missing():
    """Drawings without all of their files, newest first: (day, revision, kinds). Pictures that do not move need only a still."""
    result = []
    for r in STORE.reader().execute("SELECT day,revision,instr(svg,'<animate')>0 AS moves FROM day_art WHERE svg<>'' ORDER BY day DESC"):
        stem = f"{r['day']}-r{r['revision']}"
        kinds = [k for k in (KINDS if r['moves'] else ('still',)) if f'{stem}.{KINDS[k][0]}' not in _files]
        if kinds and stem not in _failed:
            result.append((r['day'], r['revision'], kinds))
    return result


def browser():
    """Any installed browser that can encode video: Chrome, Edge or Brave."""
    roots = [os.environ.get(name) for name in ('ProgramFiles', 'ProgramFiles(x86)', 'LocalAppData')]
    for path in (r'Google\Chrome\Application\chrome.exe', r'Microsoft\Edge\Application\msedge.exe', r'BraveSoftware\Brave-Browser\Application\brave.exe'):
        for root in roots:
            if root and Path(root, path).is_file():
                return Path(root, path)
    return None


def sweep():
    """Removes the browser profiles of filming runs that were cut off when the service was stopped."""
    for profile in Path(tempfile.gettempdir()).glob('gabios-film-*'):
        if time.time() - profile.stat().st_mtime > 3600:
            shutil.rmtree(profile, ignore_errors=True)


def film_all():
    """Opens the hidden browser and closes it when nothing is left, or when one drawing gets stuck."""
    program = browser()
    if not program or not (Path(__file__).resolve().parents[1] / 'dist' / 'film.html').is_file():
        return
    sweep()
    quiet = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    while missing():
        profile = tempfile.mkdtemp(prefix='gabios-film-')
        _job.update(name=None, at=time.monotonic())
        process = subprocess.Popen(
            [str(program), '--headless=new', f'--user-data-dir={profile}', '--no-first-run', '--no-default-browser-check', '--disable-extensions',
             '--disable-background-networking', '--disable-component-update', '--disable-sync', '--mute-audio', PAGE],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=quiet | getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0))
        try:
            while process.poll() is None and missing():
                if time.monotonic() - _job['at'] > STALLED_SECONDS:
                    STATE['last_error'] = f"{_job['name'] or 'Film sayfası'}: süre aşıldı."
                    if not _job['name']:
                        return  # the page itself does not work here; the interface keeps showing the SVG
                    _failed.add(_job['name'])
                    break
                time.sleep(0.5)
        finally:
            subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'], capture_output=True, creationflags=quiet)
            time.sleep(0.5)  # Windows lets go of the profile's files a moment later
            shutil.rmtree(profile, ignore_errors=True)
        STORE.changed('films')  # open pages fetch the new addresses


def worker():
    _wake.wait(45)  # a fresh start belongs to the pages being opened
    while True:
        _wake.clear()
        STATE['running'] = True
        try:
            film_all()
        except Exception as error:  # noqa: BLE001 - films are an extra; the drawings do not depend on them
            STATE['last_error'] = str(error)[:300]
            LOG.exception('filming failed')
        STATE['running'] = False
        _wake.wait()


def wake():
    _wake.set()


# ---- what the hidden page asks for ----------------------------------------------
@router.get('/next')
def next_drawing():
    left = missing()
    if not left:
        return {}
    day, revision, kinds = left[0]
    _job.update(name=f'{day}-r{revision}', at=time.monotonic())
    return JSONResponse({'day': day, 'revision': revision, 'want': kinds, 'url': f'/api/day-art/{day}.svg?v={revision}'}, headers={'Cache-Control': 'no-store'})


def drawing(day, revision):
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', day):
        raise HTTPException(400, 'Gün YYYY-AA-GG olmalı.')
    return f'{day}-r{revision}'


def keep(stem, kind, data):
    ending, magic, _ = KINDS[kind]
    if not data.startswith(magic):
        raise HTTPException(422, 'Beklenen dosya türü değil.')
    path = folder() / f'{stem}.{ending}'
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_bytes(data)
    os.replace(temporary, path)
    _files.add(path.name)
    _job['at'] = time.monotonic()
    # An earlier revision's file has served its purpose.
    day = stem.rsplit('-r', 1)[0]
    for name in [n for n in _files if n.startswith(f'{day}-r') and n.split('.', 1)[1] == ending and n != path.name]:
        (folder() / name).unlink(missing_ok=True)
        _files.discard(name)


@router.put('/{day}/{revision}/{kind}')
async def receive(day: str, revision: int, kind: str, request: Request):
    stem = drawing(day, revision)
    if kind not in KINDS:
        raise HTTPException(404, 'Bilinmeyen dosya.')
    if int(request.headers.get('content-length') or 0) > LARGEST:
        raise HTTPException(413, 'Dosya çok büyük.')
    await run_in_threadpool(keep, stem, kind, await request.body())
    return {'kept': True}


@router.post('/{day}/{revision}/failed')
async def give_up(day: str, revision: int, request: Request):
    stem = drawing(day, revision)
    _failed.add(stem)
    STATE['last_error'] = f"{stem}: {(await request.body())[:300].decode('utf-8', 'replace')}"
    LOG.warning('film failed: %s', STATE['last_error'])
    return {'noted': True}


# ---- what the interface shows ---------------------------------------------------
@router.get('/{name}')
def film(name: str):
    match = re.fullmatch(r'\d{4}-\d{2}-\d{2}-r\d+\.(mini\.webm|webm|webp)', name)
    if not match or name not in _files:
        raise HTTPException(404, 'Bu çizimin filmi yok.')
    media = next(kind for ending, _, kind in KINDS.values() if ending == match[1])
    # The revision is part of the name, so a stored copy never goes out of date.
    return FileResponse(folder() / name, media_type=media, headers={'Cache-Control': 'private, max-age=31536000, immutable'})

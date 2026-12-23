"""Answers stay in memory until the data they were built from changes.

The store counts the commits that touch each table (Store.version). An answer remembers the counts it was built with:
asking again costs a few lookups, and an open page compares the same counts to know which of its answers are old.
"""
import hashlib
import json
import threading
import time
from collections import OrderedDict
from contextvars import ContextVar
from typing import NamedTuple

from fastapi.responses import Response

KEEP = 600
KEEP_BYTES = 32_000_000
address = ContextVar('address', default=None)  # path and query of the request being answered (door.py)
known = ContextVar('known', default=None)  # the tag of the answer the page already has

_worked = threading.local()


def breathe():
    """For long background loops: give up the interpreter 10 ms in every 60, so pages never wait for a scan."""
    now = time.perf_counter()
    if now - getattr(_worked, 'since', 0) > 0.05:
        time.sleep(0.01)
        _worked.since = time.perf_counter()


class Kept(NamedTuple):
    tables: tuple
    counts: tuple
    value: object
    size: int


class Shelf:
    def __init__(self):
        self.kept = OrderedDict()  # least recently used first
        self.size = 0
        self.places = OrderedDict()  # path and query -> key: what the door can answer by itself
        self.locks = {}
        self.guard = threading.Lock()

    def put(self, key, made):
        with self.guard:
            old = self.kept.pop(key, None)
            self.kept[key] = made
            self.size += made.size - (old.size if old else 0)
            while len(self.kept) > KEEP or (self.size > KEEP_BYTES and len(self.kept) > 1):
                gone, oldest = self.kept.popitem(last=False)
                self.size -= oldest.size
                self.locks.pop(gone, None)

    def place(self, where, key):
        with self.guard:
            self.places[where] = key
            self.places.move_to_end(where)
            while len(self.places) > 4 * KEEP:
                self.places.popitem(last=False)


def _shelf(store):
    return store.__dict__.get('_answers') or store.__dict__.setdefault('_answers', Shelf())


def signature(store, tables):
    return tuple(store.version(name) for name in tables)


def _current(store, shelf, key):
    hit = shelf.kept.get(key)
    if not hit or hit.counts != signature(store, hit.tables):
        return None
    with shelf.guard:
        if key in shelf.kept:
            shelf.kept.move_to_end(key)
    return hit


def _keep(store, key, tables, build, size=lambda value: 0):
    shelf = _shelf(store)
    hit = _current(store, shelf, key)
    if hit:
        return hit
    with shelf.guard:
        lock = shelf.locks.setdefault(key, threading.Lock())
    with lock:  # several pages asking at once share one computation
        hit = _current(store, shelf, key)
        if hit:
            return hit
        counts = signature(store, tables)  # read before building: a change meanwhile leaves this answer behind
        value = build()
        made = Kept(tuple(tables), counts, value, size(value))
        shelf.put(key, made)
        return made


def remember(store, key, tables, build):
    """The value built for this key, built again only after one of its tables changed. Callers must not modify it."""
    return _keep(store, key, tables, build).value


def pack(value):
    body = json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    return body, hashlib.blake2b(body, digest_size=12).hexdigest()


def headers(made):
    counts = ' '.join(f'{name}={count}' for name, count in zip(made.tables, made.counts))
    return {'ETag': f'"{made.value[1]}"', 'X-Gabios-Built': counts, 'Cache-Control': 'no-store'}


def answer(store, key, tables, build):
    """The same, as a finished JSON response. The door gives it again without a worker thread while it is current."""
    key = ('json', key)
    made = _keep(store, key, tables, lambda: pack(build()), lambda value: len(value[0]))
    if address.get():
        _shelf(store).place(address.get(), key)
    if known.get() == made.value[1]:
        return Response(status_code=304, headers=headers(made))
    return Response(made.value[0], media_type='application/json', headers=headers(made))


def fresh(store, tables, build):
    """An answer worked out anew every time that, like the kept ones, tells the page which data it rests on."""
    counts = signature(store, tables)
    made = Kept(tuple(tables), counts, pack(build()), 0)
    return Response(made.value[0], media_type='application/json', headers=headers(made))


def ready(store, where):
    """The answer kept for this path and query if it is still current; never builds anything."""
    shelf = store.__dict__.get('_answers')
    key = shelf.places.get(where) if shelf else None
    return _current(store, shelf, key) if key else None

"""Keeps the memory up to date: notices what the agents and the owner write, and has the store read it.

Windows's change journal names the changed files within two seconds and at next to no cost. Only where it cannot answer
(journal.py) is everything looked at again every two minutes.
"""
import logging
import math
import threading
import time

from .journal import Journal, held
from .paths import home
from .sources import ROOTS, fingerprint, forget_logs, history_root, source

LOG = logging.getLogger('gabios')
TICK, POLL = 2, 10
PAUSE = 30  # a conversation that goes on is read again this often
BLIND, WHOLE, TIDY = 120, 7200, 3600


class Keeper:
    def __init__(self, store):
        self.store = store
        self.journal = Journal([*filter(history_root, ROOTS), store.vault])  # what lies in work folders can wait for the look at everything
        self.vault, self.curated = str(store.vault).lower(), home('.codex', 'memories', 'MEMORY.md')
        self.asked = threading.Event()
        self.unsure, self.whole = True, -math.inf  # may a change have been missed; when everything was looked at last
        self.waiting, self.read = set(), {}  # transcripts with something new; when one was read
        self.open, self.polled = {}, 0  # transcripts a program has open, with their size: they can grow without a word from the journal
        self.tidy = time.monotonic() + 600

    def step(self):
        now, changes = time.monotonic(), self.journal.read()
        self.unsure |= changes is None
        if self.store.status.get('watching') is not (changes is not None):
            self.store.status['watching'] = changes is not None
            self.store.wake()
        if changes is None or any(folder.lower().startswith(self.vault) for folder, _ in changes):
            self.store.import_vault()
        changed = {path for _, path in changes or () if path}
        for path in set(map(source, changed)) - {None}:
            self.waiting.add(path)
            if held(path):
                self.open.setdefault(path, '')
            else:
                self.open.pop(path, None)
        if self.curated in changed:
            self.store.tended = None
        if now - self.polled >= POLL:
            self.polled = now
            for path, size in self.open.items():
                self.open[path] = fingerprint(path)
                if self.open[path] != size:
                    self.waiting.add(path)
        if self.asked.is_set() or now - self.whole > (BLIND if self.unsure else WHOLE):
            self.asked.clear()
            self.waiting.clear()
            self.unsure, self.whole = False, now
            self.open = {path: '' for path in self.store.scan() if held(path)}
            forget_logs()
        else:
            self.read = {path: at for path, at in self.read.items() if now - at < PAUSE}
            due = self.waiting - self.read.keys()
            if due or self.store.tended is None:
                self.waiting -= due
                self.read.update(dict.fromkeys(due, now))
                self.store.scan(due)
        if now > self.tidy:
            self.tidy = now + TIDY
            self.store.maintenance()

    def run(self, stop):
        while not stop.is_set():
            try:
                self.step()
            except Exception:
                LOG.exception('the memory could not be brought up to date')
                self.unsure = True
                self.store.status.update(phase='hata', running=False)
            stop.wait(TICK)

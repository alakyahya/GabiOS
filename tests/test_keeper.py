"""The keeper reads what changed when it changed, and looks at everything only when it has to."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from backend import keeper, sources
from backend.journal import Journal, held


class JournalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = str(Path(self.temp.name).resolve())
        self.journal = Journal([self.base])
        self.assertIsNone(self.journal.read())  # no place to go on from yet
        if self.journal.read() is None:
            self.temp.cleanup()
            self.skipTest('this drive has no change journal')

    def tearDown(self):
        self.temp.cleanup()

    def told(self):
        return {(folder.removeprefix(self.base), path and path.removeprefix(self.base)) for folder, path in self.journal.read()}

    def test_a_file_that_stays_open_is_told_once_and_again_when_it_is_closed(self):
        path = self.base + '\\a.jsonl'
        self.assertFalse(held(path))
        with open(path, 'a') as f:
            f.write('1')
            f.flush()
            self.assertEqual((self.told(), held(path)), ({('', '\\a.jsonl')}, True))
            f.write('2')
            f.flush()
            self.assertEqual(self.told(), set())
        self.assertEqual((self.told(), held(path)), ({('', '\\a.jsonl')}, False))

    def test_folders_that_were_renamed_or_removed_are_told_with_the_folder_above(self):
        os.makedirs(self.base + '\\Eski\\İç')
        Path(self.base, 'Eski', 'İç', 'a.txt').write_text('a')
        self.assertIn(('\\Eski\\İç', '\\Eski\\İç\\a.txt'), self.told())
        os.rename(self.base + '\\Eski', self.base + '\\Yeni')
        self.assertIn(('', '\\Yeni'), self.told())
        Path(self.base, 'Yeni', 'İç', 'a.txt').write_text('b')
        self.assertIn(('\\Yeni\\İç', '\\Yeni\\İç\\a.txt'), self.told())
        shutil.rmtree(self.base + '\\Yeni')
        self.assertIn('', {folder for folder, _ in self.told()})

    def test_a_later_run_goes_on_from_the_mark(self):
        mark = self.journal.mark
        Path(self.base, 'a.txt').write_text('a')
        self.assertEqual(Journal([self.base], mark).read(), {(self.base, self.base + '\\a.txt')})
        self.assertEqual(Journal([self.base], mark, files=False).read(), {(self.base, None)})
        self.assertIsNone(Journal([self.base], {drive: (1, 2) for drive in mark}).read())
        self.assertIsNone(Journal(['Q:\\yok']).read())


class KeeperTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = str(Path(self.temp.name) / '.codex')
        os.makedirs(self.root)
        self.did, self.told, self.files, self.now = [], [], [], 1000.0
        self.store = SimpleNamespace(vault=self.root + '\\Kasa', status={}, tended=0, wake=lambda: None,
                                     import_vault=lambda: self.did.append('vault'), maintenance=lambda: self.did.append('tidy'),
                                     scan=lambda paths=None: self.did.append('all' if paths is None else sorted(Path(p).name for p in paths)) or self.files)
        for patcher in (patch.object(keeper.time, 'monotonic', lambda: self.now), patch.object(sources, 'ROOTS', [self.root]), patch.object(keeper, 'ROOTS', [self.root])):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.keeper = keeper.Keeper(self.store)
        self.keeper.journal = SimpleNamespace(read=lambda: self.told.pop(0) if self.told else [])

    def tearDown(self):
        self.temp.cleanup()

    def step(self, *changes, after=2):
        self.now += after
        self.told[:] = [None if None in changes else {(str(Path(path).parent), str(path)) for path in changes}]
        self.did.clear()
        self.keeper.step()
        return self.did[:]

    def test_changes_are_read_at_once_and_a_conversation_that_goes_on_every_half_minute(self):
        path = self.root + '\\sessions\\rollout-session.jsonl'
        self.assertEqual(self.step(None), ['vault', 'all'])
        self.assertEqual(self.step(), [])
        self.assertEqual(self.step(path, self.root + '\\other.txt'), [['rollout-session.jsonl']])
        self.assertEqual(self.step(path), [])
        self.assertEqual(self.step(after=30), [['rollout-session.jsonl']])
        self.assertEqual(self.step(self.root + '\\Kasa\\Projeler\\A.md'), ['vault'])
        self.assertEqual(self.step(after=9000), ['all', 'tidy'])
        self.keeper.asked.set()
        self.assertEqual(self.step(), ['all'])

    def test_a_file_that_stays_open_is_asked_for_its_size(self):
        path = Path(self.root, 'session.jsonl')
        path.write_text('1')
        self.files.append(str(path))
        with open(path, 'a') as f:
            self.step(None)  # it was open before the service started
            self.assertEqual(self.step(after=40), [['session.jsonl']])
            self.assertEqual(self.step(after=40), [])
            f.write('2')
            f.flush()
            self.assertEqual(self.step(after=40), [['session.jsonl']])  # without a word from the journal
        self.assertEqual(self.step(path, after=40), [['session.jsonl']])
        path.write_text('123')
        self.assertEqual(self.step(after=40), [])  # from here on the journal tells

    def test_without_a_journal_everything_is_looked_at_every_two_minutes(self):
        self.assertEqual(self.step(None), ['vault', 'all'])
        self.assertIs(self.store.status['watching'], False)
        self.assertEqual(self.step(None), ['vault'])
        self.assertEqual(self.step(None, after=121), ['vault', 'all'])
        self.step(None)
        self.assertEqual(self.step(after=121), ['all'])  # one gap is made up for
        self.assertEqual(self.step(after=121), [])
        self.assertIs(self.store.status['watching'], True)


if __name__ == '__main__':
    unittest.main()

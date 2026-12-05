"""A conversation lands in the project it belongs to, not in one whose name is an everyday word it happens to use."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from backend import core

WS = r'C:\Users\x\Workspace'
ALIASES = [('ya sonra', 'Ya Sonra'), ('gelir gider', 'Kalan'), ('kalan', 'Kalan'), ('notebook', 'Notebook')]
COMMON = {'kalan', 'ya sonra'}


class ProjectForTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name) / 'Workspace'
        for folder in ('My Game', 'Notebook', 'Who', 'Who Ordered V2', 'Sites/Demos'):
            (root / folder).mkdir(parents=True)
        patches = [mock.patch.object(core, 'workspace', lambda *p: str(root.joinpath(*p))),
                   mock.patch.object(core, '_WORKSPACE', root),
                   mock.patch.object(core, 'PROJECT_GROUPS', {'Sites'}),
                   mock.patch.object(core, 'ALIASES', ALIASES),
                   mock.patch.object(core, 'COMMON_WORD_ALIASES', COMMON)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        self.temp.cleanup()

    def guess(self, cwd='', title='', text=''):
        return core.project_for({'cwd': cwd, 'title': title}, text)

    def test_everyday_words_do_not_name_a_project(self):
        self.assertEqual(self.guess(title='Kaldığın yerden devam et kanka sıfır hata kalana kadar'), 'Genel')
        self.assertEqual(self.guess(title='Kalan işleri bitir', text='kalan testleri de çalıştır'), 'Genel')
        self.assertEqual(self.guess(text='ya sonra bunu da eklesek'), 'Genel')
        self.assertEqual(self.guess(title='Öncelikli kategoriler', text='geri kalan %90 serbest'), 'Genel')

    def test_working_folder_beats_words_in_the_title(self):
        self.assertEqual(self.guess(WS + r'\My Game', "Oyun tam tarama ve Plan E'nin kalanı"), 'My Game')
        self.assertEqual(self.guess(WS + r'\Notebook', 'Ya Sonra kanalı için not'), 'Notebook')

    def test_the_project_is_still_found_when_it_is_meant(self):
        self.assertEqual(self.guess(WS + r'\gelir gider app\Hermes', 'Selam kanka'), 'Kalan')
        self.assertEqual(self.guess(r'C:\Users\x', 'Rapor', 'Kalan projesinde rapor ekranını düzelt'), 'Kalan')
        self.assertEqual(self.guess(r'C:\Users\x', 'Bak', r'C:\Users\x\Workspace\Kalan\src dosyasına bak'), 'Kalan')
        self.assertEqual(self.guess(title='Ya Sonra? YouTube kanalım için konu laboratuvarı'), 'Ya Sonra')
        self.assertEqual(self.guess(title="Notebook'ta hafıza ekranı"), 'Notebook')

    def test_background_agent_temp_folders_map_to_their_project(self):
        temp = r'\\?\C:\Users\x\AppData\Local\Temp\claude\C--Users-x-Workspace-My-Game\3be20b80'
        self.assertEqual(self.guess(temp, 'Plan E'), 'My Game')
        temp = r'C:\Users\x\AppData\Local\Temp\claude\C--Users-x-Workspace-Who-Ordered-V2\abc'
        self.assertEqual(self.guess(temp), 'Who Ordered V2')  # the longest folder wins, not "Who"

    def test_group_folders_give_the_child_project(self):
        self.assertEqual(self.guess(WS + r'\Sites\Demos\Base - Test'), 'Demos')

    def test_leaked_sentences_and_files_are_not_projects(self):
        self.assertEqual(self.guess(WS + r'\Blueland.'), 'Blueland')
        self.assertEqual(self.guess(WS + r'\notes.txt'), 'Genel')

    def test_no_alias_file_means_folders_only(self):
        with mock.patch.object(core, 'ALIASES', []), mock.patch.object(core, 'COMMON_WORD_ALIASES', set()):
            self.assertEqual(self.guess(title='Kalan projesi'), 'Genel')
            self.assertEqual(self.guess(WS + r'\My Game'), 'My Game')


if __name__ == '__main__':
    unittest.main()

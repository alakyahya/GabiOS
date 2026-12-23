"""The list of projects comes out of the conversations: what Claude reads in them, and what the person says about the list."""
import re
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import claude_client, domain_v2, links, project_reader as reader, projects, steward
from backend.claude_client import Declined
from backend.core import Store, source_time
from backend.sources import conversation, turn

WS = str(links.WORKSPACE)
ORDER = 'You are the reviewer. Look at every file and say what is wrong with it. ' * 9


class Claude:
    """Answers like Claude would: a conversation is about the first name of `about` that occurs in it."""

    def __init__(self, about, renamed=(), declines=None, tidy=None):
        self.about, self.renamed, self.declines, self.tidied = about, renamed, declines, tidy or {}
        self.prompts = []

    def __call__(self, prompt, system, *_, **__):
        self.prompts.append(prompt)
        if system == reader.TIDY:
            return self.tidied, 0.0
        if self.declines and self.declines in prompt:
            raise Declined('no')
        blocks = re.findall(r'^#(\d+)\n([\s\S]*?)(?=\n\n#\d+\n|\Z)', prompt, re.M)
        found = {number: next((name for word, name in self.about.items() if word in text), None) for number, text in blocks}
        new = [{'name': name, 'about': name + ' hakkında.', 'also': []} for name in dict.fromkeys(found.values()) if name]
        return {'links': found, 'new': new, 'renamed': [{'from': a, 'to': b} for a, b in self.renamed]}, 0.0


class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        base = Path(self.temp.name)
        self.store = Store(base / 'data', base / 'vault')
        with patch('threading.Thread.start'):
            for part in (domain_v2, projects, reader, steward):
                part.setup(self.store)
        app = FastAPI()
        for part in (domain_v2, projects, reader, steward):
            app.include_router(part.router)
        self.client = TestClient(app)
        self.minute = 0

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def talk(self, name, *texts, cwd='', **more):
        self.minute += 1
        stamp = f'2026-05-01T{self.minute // 60:02}:{self.minute % 60:02}:00Z'
        turns = [turn('user' if n % 2 == 0 else 'assistant', text, stamp) for n, text in enumerate(texts)]
        self.store.capture({**conversation('Codex', name, turns, name + '.jsonl', cwd=cwd or str(links.HOME), created=stamp), **more})

    def read(self, claude, **options):
        with patch.object(claude_client, 'routes', return_value=['api']), patch.object(claude_client, 'ask_json', side_effect=claude):
            reader.catch_up(asked=True, **options)
        return claude

    def of(self, *names):
        rows = dict(self.store.db.execute('select session_id,project from conversations').fetchall())
        return [rows[name] for name in names] if len(names) > 1 else rows[names[0]]

    def card(self, title):
        return next((self.store.note(n['id']) for n in self.store.records() if n.get('entity_type') == 'project' and n['title'] == title), None)

    def listed(self):
        return sorted(c['title'] for c in projects.cards() if projects.found(c) and not c.get('archived'))

    def undo(self, action):
        response = self.client.post(f'/api/steward/actions/{action}/undo')
        self.assertEqual(response.status_code, 200, response.text)

    def last(self, kind):
        return self.store.db.execute('select id from steward_actions where action=? order by id desc', (kind,)).fetchone()[0]

    # ---- finding them -----------------------------------------------------------------------
    def test_projects_come_out_of_what_the_person_says(self):
        for name, more in (('testler', {}), ('kapi', {'purpose': 'Boş bir klasör.', 'filled': {'purpose': 'Boş bir klasör.'}}), ('Defter', {'purpose': 'Yazılarım.', 'state': 'active', 'filled': {'purpose': 'Klasör.'}}),
                           ('Eski', {'purpose': 'Bir klasör.', 'state': 'paused', 'filled_by': 'Kâhya'})):
            self.store.put_note({'title': name, 'project': name, 'body': '', 'entity_type': 'project', 'properties': {'origin': 'workspace_folder', **more}}, actor='GabiOS')
        self.talk('game', 'Kapı oyununda kapılar açılmıyor', 'Baktım', 'Şimdi oldu', cwd=WS + r'\Old Name')
        self.talk('chat', 'İstanbulda hava nasıl olacak acaba', cwd=WS + r'\Notes')
        self.talk('order', ORDER, cwd=WS + r'\Old Name\art')
        self.assertEqual(self.of('game', 'chat', 'order'), ['', '', ''])  # folders alone make no project
        self.assertEqual(self.client.get('/api/v3/projects/reading').json()['waiting'], 2)
        claude = self.read(Claude({'Kapı oyunu': 'Kapı!'}))
        self.assertEqual(self.of('game', 'chat', 'order'), ['Kapı!', '', 'Kapı!'])
        self.assertEqual(self.listed(), ['Kapı!'])
        self.assertIsNone(self.card('kapi'))  # the card that stood for the folder has become the card of the project
        self.assertEqual(self.card('Kapı!')['properties']['purpose'], 'Kapı! hakkında.')
        self.assertEqual((self.card('testler')['archived'], self.card('testler')['properties']['dismissed']), (True, 'unspoken'))
        self.assertIn('folder: ~workspace\\Old Name', claude.prompts[0])
        self.assertEqual(projects.add('defter', 'Not tutma uygulaması.'), 'defter')
        self.assertEqual((self.card('defter')['archived'], self.card('defter')['properties']['purpose'], self.card('defter')['properties']['state']), (False, 'Yazılarım.', 'active'))
        self.assertEqual((projects.add('Eski', 'Resim defteri.'), self.card('Eski')['properties']['purpose'], self.card('Eski')['properties']['state']), ('Eski', 'Resim defteri.', 'unknown'))
        # Nothing is read twice.
        self.assertEqual(self.read(Claude({})).prompts, [])
        self.talk('game', 'Kapı oyununda kapılar açılmıyor', 'Baktım', 'Şimdi oldu', 'Güzel', 'Devam', cwd=WS + r'\Old Name')
        self.assertEqual(self.read(Claude({})).prompts, [])
        # A conversation that grew a lot can have become about something else.
        self.talk('game', 'Kapı oyununda kapılar açılmıyor', *['Tamam', 'Yemek tarifi için bölüm yaz'] * 6, cwd=WS + r'\Old Name')
        self.read(Claude({'Yemek tarifi': 'Tarif Defteri'}))
        self.assertEqual(self.of('game'), 'Tarif Defteri')

    def test_a_new_name_is_taken_over_and_the_old_one_still_leads_there(self):
        self.talk('early', 'Robotlar için yarış oyunu yapalım', cwd=WS + r'\Race')
        self.read(Claude({'yarış': 'Race'}))
        record = self.store.put_note({'title': 'Karar', 'body': 'x', 'project': 'Race'})
        self.talk('late', 'Oyunun adı artık Rush! ona göre düzelt', cwd=WS + r'\Race')
        claude = self.read(Claude({'Rush!': 'Rush!'}, renamed=[('Race', 'Rush!')]))
        self.assertIn('- Race: Race hakkında.', claude.prompts[0])
        self.assertEqual(self.of('early', 'late'), ['Rush!', 'Rush!'])
        self.assertEqual((self.listed(), self.card('Rush!')['properties']['aliases']), (['Rush!'], ['Race']))
        self.assertEqual(self.store.note(record['id'])['project'], 'Rush!')
        self.assertEqual(self.store.project_name('race'), 'Rush!')
        # Taking it back is a decision: the same name is not proposed again.
        self.undo(self.last('rename_project'))
        self.assertEqual((self.listed(), self.of('early')), (['Race'], 'Race'))
        self.assertEqual(self.store.note(record['id'])['project'], 'Race')
        self.talk('later', 'Rush! için ses ekle', cwd=WS + r'\Race')
        claude = self.read(Claude({'ses ekle': 'Race'}, renamed=[('Race', 'Rush!')]))
        self.assertIn('Projects the person named: Race', claude.prompts[0])
        self.assertEqual(self.of('early', 'late', 'later'), ['Race'] * 3)

    def test_one_conversation_that_claude_declines_costs_the_others_nothing(self):
        for number in range(5):
            self.talk(f'c{number}', f'Kapı oyunu için {number} numaralı işi yap' if number != 3 else 'Yasak bir iş yap bana lütfen', cwd=WS + r'\Kap')
        claude = self.read(Claude({'Kapı oyunu': 'Kapı!'}, declines='Yasak'))
        self.assertEqual(self.of('c0', 'c1', 'c2', 'c4'), ['Kapı!'] * 4)
        self.assertEqual(self.of('c3'), 'Kapı!')  # its folder says so
        self.assertEqual(self.read(Claude({})).prompts, [])
        self.assertLess(len(claude.prompts), 8)

    def test_the_list_is_put_in_order_when_it_has_grown(self):
        for number, name in enumerate(('Bir', 'İki', 'Üç', 'Dört')):
            self.talk(f'c{number}', f'{name} adlı uygulama için ekran yap')
        self.store.put_note({'title': 'Görev', 'body': '', 'project': 'Üç', 'entity_type': 'task', 'properties': {}})
        about = {name + ' adlı': name for name in ('Bir', 'İki', 'Üç', 'Dört')}
        claude = self.read(Claude(about, tidy={'merge': [{'from': 'İki', 'into': 'Bir', 'why': 'Aynı uygulama.'}], 'drop': [{'name': 'Dört', 'why': 'Bir kerelik soru.'}]}))
        self.assertEqual(len(claude.prompts), 2)
        self.assertEqual(self.listed(), ['Bir', 'Üç'])
        self.assertEqual(self.of('c0', 'c1', 'c2', 'c3'), ['Bir', 'Bir', 'Üç', ''])
        self.assertEqual(self.store.project_name('İki'), 'Bir')
        self.undo(self.last('merge_project'))
        self.undo(self.last('drop_project'))
        self.assertEqual(self.listed(), ['Bir', 'Dört', 'Üç', 'İki'])
        self.assertEqual(self.of('c0', 'c1', 'c2', 'c3'), ['Bir', 'İki', 'Üç', 'Dört'])
        with patch.object(claude_client, 'ask_json', return_value=(claude.tidied, 0.0)):
            reader.tidy()
        self.assertEqual(self.listed(), ['Bir', 'Dört', 'Üç', 'İki'])

    def test_orders_that_nothing_places_are_asked_about_once(self):
        for number in range(3):
            self.talk(f'o{number}', f'Create picture {number} for the garden game. ' + ORDER)
        claude = self.read(Claude({'garden': 'Bahçe'}))
        self.assertEqual(claude.prompts[0].count('\n#'), 1)
        self.assertEqual(self.of('o0', 'o1', 'o2'), ['Bahçe'] * 3)
        self.talk('o3', 'Create picture 77 for the garden game. ' + ORDER)
        self.assertEqual(self.of('o3'), 'Bahçe')

    def test_orders_wait_for_company_but_not_for_ever(self):
        self.talk('o', 'Create a picture for the garden game. ' + ORDER)
        written = source_time(self.store.sessions()[0]['last_at'])
        with patch.object(claude_client, 'routes', return_value=['api']), patch.object(claude_client, 'ask_json', side_effect=Claude({'garden': 'Bahçe'})):
            for hours, of in ((2, ''), (25, 'Bahçe')):
                with patch.object(reader.time, 'time', return_value=written + hours * 3600):
                    self.assertEqual(reader.catch_up(), bool(of))
                self.assertEqual(self.of('o'), of)

    def test_without_claude_the_folder_the_person_works_in_names_the_project(self):
        self.talk('a', 'Kapıyı düzelt lütfen artık', cwd=WS + r'\My Game\art')
        self.talk('b', 'Menüyü de düzelt sonra', cwd=WS + r'\My Game')
        self.talk('c', 'Bugün hava nasıl olacak')
        self.talk('d', 'Defterdeki yazıları topla', cwd=r'D:\Work\Notebook')
        self.talk('order', ORDER, cwd=WS + r'\My Game\src')
        self.talk('order elsewhere', 'Another order. ' + ORDER, cwd=WS + r'\Testler')
        with patch.object(claude_client, 'routes', return_value=[]), patch.object(claude_client, 'api_key', return_value=''):
            reader.catch_up()
        self.assertEqual(self.of('a', 'b', 'c', 'd', 'order', 'order elsewhere'), ['My Game', 'My Game', '', 'Notebook', 'My Game', ''])
        self.assertEqual(self.listed(), ['My Game', 'Notebook'])
        # Once Claude can be asked, it reads them.
        self.read(Claude({'Kapıyı': 'Kapı!', 'Menüyü': 'Kapı!'}))
        self.assertEqual(self.of('a', 'b', 'order'), ['Kapı!'] * 3)

    def test_a_claude_that_is_away_is_waited_for(self):
        self.talk('a', 'Kapıyı düzelt lütfen artık', cwd=WS + r'\My Game')
        with patch.object(claude_client, 'routes', return_value=[]), patch.object(claude_client, 'api_key', return_value='resting'):
            self.assertFalse(reader.catch_up(asked=True))
        self.assertEqual((self.of('a'), self.listed()), ('', []))
        self.read(Claude({'Kapıyı': 'Kapı!'}))
        self.talk('b', 'Başka bir işe başlıyoruz bugün', cwd=WS + r'\Yeni klasör')
        with patch.object(claude_client, 'routes', return_value=[]), patch.object(claude_client, 'api_key', return_value=''):
            self.assertFalse(reader.catch_up(asked=True))
        self.assertEqual((self.of('b'), self.listed()), ('', ['Kapı!']))

    def test_a_project_named_at_the_beginning_gets_its_card(self):
        self.talk('declared', 'Selam, hafızaya bak', project='Yerel Deneme')
        self.read(Claude({}))
        self.assertEqual((self.of('declared'), self.listed()), ('Yerel Deneme', ['Yerel Deneme']))

    def test_what_was_captured_before_gets_its_facts_and_keeps_its_name_until_it_is_read(self):
        self.talk('old', 'Kapı oyunu için ekran yap', cwd=WS + r'\Old')
        self.store.db.execute("update conversations set project='Old'")
        self.store.db.execute('delete from conversation_links')
        self.store.db.commit()
        self.assertEqual((reader.fill(), self.of('old')), (1, 'Old'))
        self.assertEqual(reader.fill(), 0)
        self.read(Claude({'Kapı oyunu': 'Kapı!'}))
        self.assertEqual(self.of('old'), 'Kapı!')

    def folder_card(self, title, folder, was=None, archived=False, **more):
        """A card as version 1 made it for a folder; `was` is its title before the person changed it."""
        edit = [{'text': 'Çalışma kaydı updated', 'actor': 'user', 'previous': {'title': was, 'archived': False}}] if was else []
        self.store.put_note({'title': title, 'project': title, 'body': '', 'entity_type': 'project', 'archived': archived, 'history': [*edit, {'text': 'Workspace klasöründe bulundu'}],
                             'properties': {'origin': 'workspace_folder', 'folder': WS + '\\' + folder, **more}}, actor='system')

    def test_what_the_person_decided_about_the_card_of_a_folder_stands(self):
        self.folder_card('Köşe Kafe', r'Siteler\kafe', was='kafe', aliases=['kafe'])
        self.folder_card('Takvim', 'Takvim', was='Takvim', archived=True)
        self.folder_card('defter', 'defter', was='defter', next_step='Kapak çiz')
        self.talk('a', 'Kafe sitesine menü ekle', cwd=WS + r'\Siteler\kafe')
        self.talk('b', 'Takvim için yeni ay ekle', cwd=WS + r'\Takvim')
        self.talk('c', 'Defter! için kapak çiz', cwd=WS + r'\defter')
        claude = self.read(Claude({'Kafe': 'Kafe', 'Takvim': 'Takvim', 'Defter!': 'Defter!'}))
        self.assertIn('- Köşe Kafe (also: kafe)', claude.prompts[0])
        self.assertEqual(self.of('a', 'b', 'c'), ['Köşe Kafe', 'Takvim', 'Defter!'])
        self.assertEqual((self.listed(), self.card('Takvim')['archived']), (['Defter!', 'Köşe Kafe'], True))
        self.assertEqual(self.card('Defter!')['properties']['next_step'], 'Kapak çiz')  # to have worked with a card says nothing about its name

    def test_without_claude_a_card_from_before_says_which_folder_is_a_project(self):
        self.folder_card('Köşe Kafe', r'Siteler\kafe', was='kafe', aliases=['kafe'])
        self.folder_card('cicek', r'Siteler\cicek')
        self.folder_card('bos', r'Siteler\bos')
        self.folder_card('deneme', r'Siteler\deneme', dismissed='user')
        for name, folder in (('a', r'kafe\sayfa'), ('b', 'cicek'), ('c', 'deneme'), ('d', 'yeni')):
            self.talk(name, 'Bu sayfayı düzelt lütfen artık', cwd=WS + '\\Siteler\\' + folder)
        with patch.object(claude_client, 'routes', return_value=[]), patch.object(claude_client, 'api_key', return_value=''):
            reader.catch_up()
        self.assertEqual(self.of('a', 'b', 'c', 'd'), ['Köşe Kafe', 'cicek', '', 'Siteler'])
        self.assertEqual((self.listed(), self.card('bos')['properties']['dismissed']), (['Köşe Kafe', 'Siteler', 'cicek'], 'unspoken'))

    # ---- what the person says -----------------------------------------------------------------
    def test_the_person_places_a_conversation(self):
        session = '11111111-2222-4333-8444-555555555555'
        self.talk(session, 'Bir şeyler yapalım bugün', cwd=WS + r'\Kap')
        self.talk('child', ORDER, parent=session)
        self.read(Claude({'yapalım': 'Kapı!'}))
        self.assertEqual(self.of(session, 'child'), ['Kapı!', 'Kapı!'])
        sha = self.store.db.execute('select hash from conversations where session_id=?', (session,)).fetchone()[0]
        choose = lambda name: self.client.post('/api/v3/projects/choose', json={'conversations': [sha], 'project': name})
        moved = choose('Pencere').json()
        self.assertEqual((moved['project'], moved['followed']), ('Pencere', 1))
        self.assertEqual((self.of(session, 'child'), self.listed()), (['Pencere', 'Pencere'], ['Kapı!', 'Pencere']))
        undo = lambda change: self.client.post(f'/api/v3/projects/choose/{change}/undo').status_code
        self.assertEqual((undo(moved['change']), self.of(session, 'child'), undo(moved['change'])), (200, ['Kapı!', 'Kapı!'], 404))
        self.assertEqual(choose('Pencere').json()['project'], 'Pencere')
        self.talk(session, *['Bir şeyler yapalım bugün', 'Olur'] * 9, cwd=WS + r'\Kap')
        self.assertEqual(self.read(Claude({'yapalım': 'Kapı!'})).prompts, [])
        self.assertEqual(self.of(session), 'Pencere')
        sha = self.store.db.execute('select hash from conversations where session_id=?', (session,)).fetchone()[0]
        self.assertEqual(choose('').json()['project'], '')
        self.assertEqual(self.of(session, 'child'), ['', ''])
        self.assertEqual(self.client.post('/api/v3/projects/choose', json={'conversations': [sha, 'nothing'], 'project': 'x'}).status_code, 404)

    def test_moving_an_order_leaves_the_others_in_its_folder_where_they_are(self):
        self.talk('mine', 'Kapı oyunu için ekran yap', 'Olur', 'Tamam', cwd=WS + r'\Kapı Oyunu')
        for name, folder in (('a', r'\build\a'), ('b', r'\build\a'), ('c', r'\build\b')):
            self.talk(name, ORDER + name, cwd=WS + r'\Kapı Oyunu' + folder)
        self.read(Claude({'Kapı oyunu': 'Kapı!'}))
        self.assertEqual(self.of('a', 'b', 'c'), ['Kapı!'] * 3)
        sha = self.store.db.execute("select hash from conversations where session_id='a'").fetchone()[0]
        moved = self.client.post('/api/v3/projects/choose', json={'conversations': [sha], 'project': 'Pencere'}).json()
        self.assertEqual((moved['followed'], self.of('a', 'b', 'c')), (0, ['Pencere', 'Kapı!', 'Kapı!']))

    def test_the_person_merges_and_dismisses(self):
        self.talk('a', 'Kapı oyunu için ekran yap')
        self.talk('b', 'Pencere oyunu için ekran yap')
        self.read(Claude({'Kapı oyunu': 'Kapı!', 'Pencere oyunu': 'Pencere'}))
        door, window = self.card('Kapı!'), self.card('Pencere')
        task = self.client.post('/api/v2/tasks', json={'title': 'Cam', 'properties': {'project_id': window['id']}}).json()
        self.assertEqual(self.client.post(f"/api/v3/projects/{window['id']}/merge", json={'into': door['id']}).status_code, 200)
        self.assertEqual((self.of('a', 'b'), self.listed()), (['Kapı!', 'Kapı!'], ['Kapı!']))
        moved = self.store.note(task['id'])
        self.assertEqual((moved['project'], moved['properties']['project_id']), ('Kapı!', door['id']))
        self.assertEqual(self.client.post(f"/api/v3/projects/{window['id']}/merge", json={'into': door['id']}).status_code, 422)
        self.undo(self.last('merge_project'))
        self.assertEqual((self.of('a', 'b'), self.listed()), (['Kapı!', 'Pencere'], ['Kapı!', 'Pencere']))
        moved = self.store.note(task['id'])
        self.assertEqual((moved['project'], moved['properties']['project_id']), ('Pencere', window['id']))
        # No project, says the person: that stands, whatever Claude reads later.
        self.assertEqual(self.client.post(f"/api/v3/projects/{window['id']}/dismiss").status_code, 200)
        self.assertEqual((self.of('b'), self.listed()), ('', ['Kapı!']))
        self.talk('c', 'Pencere oyunu için ses yap')
        claude = self.read(Claude({'Pencere oyunu': 'Pencere'}))
        self.assertIn('No projects, the person said: Pencere', claude.prompts[0])
        self.assertEqual((self.of('c'), self.listed()), ('', ['Kapı!']))
        sha = self.store.db.execute("select hash from conversations where session_id='c'").fetchone()[0]
        self.assertEqual(self.client.post('/api/v3/projects/choose', json={'conversations': [sha], 'project': 'pencere'}).status_code, 409)
        # Until they bring the card back: then it has what it had, and Claude does not put it away again.
        back = self.client.patch('/api/v2/projects/' + window['id'], json={'expectedRevision': self.card('Pencere')['revision'], 'archived': False})
        self.assertEqual(back.status_code, 200, back.text)
        self.assertEqual((self.of('a', 'b', 'c'), self.listed()), (['Kapı!', 'Pencere', ''], ['Kapı!', 'Pencere']))
        self.assertTrue(projects.chosen(self.card('Pencere')))

    def test_a_project_comes_back_with_what_it_had(self):
        self.talk('a', 'Kapı oyunu için ekran yap')
        self.talk('b', 'Kapı oyunu için menü yap')
        self.talk('c', 'Pencere oyunu için ekran yap')
        self.read(Claude({'Kapı oyunu': 'Kapı!', 'Pencere oyunu': 'Pencere'}))
        sha = dict(self.store.db.execute('select session_id,hash from conversations').fetchall())
        read = self.store.put_note({'title': 'Menü', 'body': 'Menü sade.', 'project': 'Kapı!', 'status': 'Geçerli', 'sources': [{'conversation': sha['b'], 'quote': 'menü'}]})['id']
        self.store.db.execute("update notes set data=json_remove(data,'$.project_by') where id=?", (read,))
        self.store.db.commit()
        door, filed = self.card('Kapı!'), lambda: (self.store.note(read)['project'], self.store.note(read).get('project_by'))
        self.client.post(f"/api/v3/projects/{door['id']}/dismiss")
        self.assertEqual((self.of('a', 'b'), filed()), (['', ''], ('Genel', None)))
        self.assertEqual([page.stem for page in (self.store.vault / 'Projeler').glob('*.md')], ['Pencere'])  # nor is it one in the vault
        self.assertNotIn('Kapı!', (self.store.vault / 'Başlangıç.md').read_text(encoding='utf-8'))
        # Meanwhile the person has put one of its conversations somewhere else: there it stays.
        self.client.post('/api/v3/projects/choose', json={'conversations': [sha['a']], 'project': 'Pencere'})
        made = self.client.post('/api/v2/projects', json={'title': 'kapı!', 'purpose': 'Benim oyunum.'})
        self.assertEqual((made.status_code, made.json()['id'], made.json()['purpose'], made.json()['archived']), (201, door['id'], 'Benim oyunum.', False), made.text)
        self.assertEqual((self.of('a', 'b'), filed()), (['Pencere', made.json()['title']], (made.json()['title'], None)))
        # Its record goes on following its conversation, and the page of every project is up to date.
        self.client.post('/api/v3/projects/choose', json={'conversations': [sha['b']], 'project': 'Pencere'})
        self.assertEqual(filed(), ('Pencere', None))
        page = (self.store.vault / 'Projeler' / 'Pencere.md').read_text(encoding='utf-8')
        self.assertIn('Menü sade.', page)

    def test_a_folder_that_is_a_project_after_all(self):
        self.store.put_note({'title': 'Atölye', 'project': 'Atölye', 'body': '', 'entity_type': 'project', 'properties': {'origin': 'workspace_folder'}}, actor='GabiOS')
        self.talk('a', 'Selam', cwd=WS + r'\Atölye')
        self.talk('b', 'Kapı oyunu için ekran yap')
        self.read(Claude({'Kapı oyunu': 'Kapı!'}))
        self.assertEqual((self.of('a'), self.listed(), self.card('Atölye')['properties']['dismissed']), ('', ['Kapı!'], 'unspoken'))
        card = self.card('Atölye')
        self.client.patch('/api/v2/projects/' + card['id'], json={'expectedRevision': card['revision'], 'archived': False})
        self.assertEqual((self.of('a'), self.listed()), ('Atölye', ['Atölye', 'Kapı!']))
        with patch.object(links.os.path, 'isdir', return_value=True):
            self.assertEqual(self.client.get('/api/v2/projects/' + card['id']).json()['folders'], [])
            self.talk('c', 'Atölye için raf çiz', cwd=WS + r'\Atölye')
            self.read(Claude({'raf': 'Atölye'}))
            self.assertEqual([f.lower() for f in self.client.get('/api/v2/projects/' + card['id']).json()['folders']], [WS.lower() + r'\atölye'])

    def test_a_project_made_or_renamed_by_hand_is_the_persons(self):
        made = self.client.post('/api/v2/projects', json={'title': 'Defter'}).json()
        self.talk('a', 'Defter için sayfa yap bana')
        self.read(Claude({'Defter': 'Defter'}))
        renamed = self.client.patch('/api/v2/projects/' + made['id'], json={'expectedRevision': self.store.note(made['id'])['revision'], 'title': 'Not Defteri'})
        self.assertEqual(renamed.status_code, 200, renamed.text)
        self.assertEqual((renamed.json()['aliases'], self.of('a')), (['Defter'], 'Not Defteri'))
        self.talk('b', 'Ajanda için sayfa yap bana')
        self.read(Claude({'Ajanda': 'Not Defteri'}, renamed=[('Not Defteri', 'Ajanda')]))
        self.assertEqual((self.of('a', 'b'), self.listed()), (['Not Defteri'] * 2, ['Not Defteri']))

    # ---- its card -------------------------------------------------------------------------------
    def test_steward_fills_and_later_refreshes_only_its_own_fields(self):
        self.talk('a', '# AGENTS.md instructions\n\n<INSTRUCTIONS>\nKurallar\n</INSTRUCTIONS>\nPlatform oyunu için ekran yap')
        self.read(Claude({'Platform': 'Oyun'}))
        first = {'purpose': 'Platform oyunu.', 'next_step': 'Ses ekle.', 'state': 'active'}
        with patch.object(claude_client, 'ask_json', return_value=(first, 0.0)) as asked:
            self.assertEqual(steward.project_job(), 1)
        self.assertIn('"opening": "Platform oyunu için ekran yap"', asked.call_args[0][0])
        card = self.card('Oyun')['properties']
        self.assertEqual((card['purpose'], card['next_step'], card['state']), ('Platform oyunu.', 'Ses ekle.', 'active'))
        # The user rewrites the purpose; the work goes on.
        note = self.card('Oyun')
        self.store.put_note({'id': note['id'], 'properties': {**note['properties'], 'purpose': 'Benim tanımım.'}}, expected=note['revision'], actor='user')
        self.store.capture(conversation('Codex', 'b', [turn('user', 'Oyun devam', '2027-01-01T00:00:00Z')], 'b.jsonl', cwd=str(links.HOME)))
        self.store.db.execute("update conversation_links set project='Oyun',rule='claude' where session_id='b'")
        links.settle(self.store)
        second = {'purpose': 'Başka amaç.', 'next_step': 'Menüyü bitir.', 'state': 'active'}
        # Work goes on all day, but a card is asked about at most once a day.
        with patch.object(claude_client, 'ask_json', side_effect=AssertionError('asked too early')):
            self.assertEqual(steward.project_job(), 0)
        with patch.object(claude_client, 'ask_json', return_value=(second, 0.0)), patch.object(steward, 'CARD_REST', timedelta(0)):
            steward.project_job()
        card = self.card('Oyun')['properties']
        self.assertEqual((card['purpose'], card['next_step']), ('Benim tanımım.', 'Menüyü bitir.'))

    def test_steward_looks_at_the_newest_conversations_whatever_form_their_times_have(self):
        for n, stamp in enumerate(('2026-05-03T10:00:00Z', '1788000000000', '2026-05-04T10:00:00Z', '1777700000')):  # May 3, August 29, May 4, May 2
            self.store.capture(conversation('Codex', f's{n}', [turn('user', f'Kapı oyunu, {n}. iş', stamp)], f's{n}.jsonl', cwd=str(links.HOME)))
        self.read(Claude({'Kapı oyunu': 'Kapı!'}))
        with patch.object(claude_client, 'ask_json', return_value=({}, 0.0)) as asked:
            steward.project_job()
        self.assertEqual(re.findall(r'"opening": "Kapı oyunu, (\d)', asked.call_args[0][0]), ['1', '2', '0', '3'])

    def test_what_is_known_about_a_project(self):
        self.talk('a', 'Kapı oyunu için ekran yap', cwd=WS + r'\Kap')
        self.talk('order', ORDER, cwd=WS + r'\Kap\art')
        self.talk('selam', 'Selam kanka', cwd=WS + r'\Kap')
        self.read(Claude({'Kapı oyunu': 'Kapı!'}))
        self.store.put_note({'title': 'Karar', 'body': 'x', 'project': 'Kapı!', 'status': 'Geçerli'})
        with patch.object(links.os.path, 'isdir', return_value=True):
            known = self.client.get('/api/v3/projects').json()['projects']['Kapı!']
        self.assertEqual((known['conversations'], known['agents'], known['valid'], known['last_activity'][:16]), (3, {'Codex': 3}, 1, '2026-05-01T00:03'))
        self.assertEqual(known['folder'].lower(), WS.lower() + r'\kap')

    def test_what_codex_remembers_follows_the_project_and_comes_once(self):
        self.talk('a', 'Kapı oyunu için ekran yap', cwd=WS + r'\Kap')
        self.read(Claude({'Kapı oyunu': 'Kapı!'}))
        memory = Path(self.temp.name) / 'MEMORY.md'
        lines = ('for the door game keep every sound short and dry, never an echo', 'the user said â€œgÃ¼zel kalsÄ±nâ€\x9d about the main menu of the door game')
        memory.write_text('\n'.join(('# Task Group: Kapı sesleri', 'applies_to: cwd=' + WS + r'\Kap', '## User preferences', *('- ' + line for line in lines))), encoding='utf-8')
        kept = lambda: {n['body']: (n['project'], bool(n.get('superseded_by'))) for n in self.store.all_notes() if not n.get('entity_type')}
        with patch('backend.core.home', return_value=str(memory)):
            self.store.import_curated()
            mended = 'the user said “güzel kalsın” about the main menu of the door game'
            self.assertEqual(kept(), {lines[0]: ('Kapı!', False), mended: ('Kapı!', False)})
            # The steward merges one of them; then the game gets another name.
            merged = next(n for n in self.store.all_notes() if n['body'] == lines[0])
            self.store.put_note({'id': merged['id'], 'superseded_by': 'MEM-other'}, actor='Kâhya')
            projects.rename(self.card('Kapı!'), 'Eşik', 'Yeni adı bu.')
            links.settle(self.store)
            self.store.import_curated()
        self.assertEqual(kept(), {lines[0]: ('Eşik', True), mended: ('Eşik', False)})

    def test_what_codex_remembers_does_not_undo_what_the_person_did_with_it(self):
        self.talk('a', 'Kapı oyunu için ekran yap', cwd=WS + r'\Kap')
        self.talk('b', 'Pencere sitesi için sayfa yap')
        self.read(Claude({'Kapı oyunu': 'Kapı!', 'Pencere': 'Pencere'}))
        memory = Path(self.temp.name) / 'MEMORY.md'
        removed, general, moved, merged, loose = (f'when the user says “{word}”, do just that and report the result in one line' for word in ('sil', 'yap', 'taşı', 'birleştir', 'selam'))

        def written(heading='Kapı sesleri', task='[Task 1]'):
            groups = (heading, r'\Kap', (removed, general, moved, merged)), ('Sohbet', r'\Pen', (loose,))
            memory.write_text('\n'.join(line for name, folder, lines in groups for line in (
                '# Task Group: ' + name, 'applies_to: cwd=' + WS + folder, '## User preferences', *(f'- {text} {task}' for text in lines))), encoding='utf-8')
            with patch('backend.core.home', return_value=str(memory)):
                self.store.import_curated()
            return {n['quote'].partition(' [')[0]: n for n in self.store.all_notes() if not n.get('entity_type')}

        first = written()
        # What was said in no project is no rule for all of them.
        self.assertEqual({text: n['project'] for text, n in first.items()}, dict.fromkeys((removed, general, moved, merged), 'Kapı!'))
        for text, change, actor in ((removed, {'excluded_curation': True}, 'user'), (general, {'project': 'Genel', 'body': 'Yap dersem yap.'}, 'user'),
                                    (moved, {'project': 'Pencere'}, 'Codex'), (merged, {'superseded_by': 'MEM-other'}, 'Kâhya')):
            self.store.put_note({'id': first[text]['id'], **change}, actor=actor)
        count = lambda: tuple(self.store.db.execute("select count(*),sum(data->>'$.revision') from notes").fetchone())
        settled = count()
        # Codex writes its file anew: the same words, other headings, other numbers.
        for again in ({}, {'task': '[Task 3][Task 4]'}, {'heading': 'Oyunun sesleri', 'task': '[Task 2] [ad-hoc note]'}):
            later = written(**again)
            self.assertEqual(count(), settled, again)
        self.assertEqual([later[text]['project'] for text in (removed, general, moved, merged)], ['Kapı!', 'Genel', 'Pencere', 'Kapı!'])
        self.assertEqual((later[removed]['excluded_curation'], later[merged]['superseded_by'], later[general]['body']), (True, 'MEM-other', 'Yap dersem yap.'))
        # Its folder turns out to belong to a project: there it has its place.
        self.talk('c', 'Pencere sitesinin menüsünü yap', cwd=WS + r'\Pen')
        self.read(Claude({'Pencere': 'Pencere'}))
        self.assertEqual(written()[loose]['project'], 'Pencere')


if __name__ == '__main__':
    unittest.main()

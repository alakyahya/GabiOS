"""The way in: who may ask, answers from memory, several answers in one request, and news about changes."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.core import Store
from backend.door import Door, events
from backend.readcache import answer, fresh

TOKEN = 'dogru-anahtar'


class DoorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / 'data', Path(self.temp.name) / 'vault')
        self.runs = []
        app = FastAPI()

        @app.get('/api/titles')
        def titles(prefix: str = ''):
            def build():
                self.runs.append(prefix)
                return {'titles': sorted(n['title'] for n in self.store.records() if n['title'].startswith(prefix))}
            return answer(self.store, ('titles', prefix), ('notes',), build)

        @app.get('/api/plain')
        def plain():
            return {'plain': True}

        @app.get('/api/missing')
        def missing():
            raise HTTPException(404, 'Kayıt bulunamadı')

        @app.get('/api/broken')
        def broken():
            raise RuntimeError('boom')

        @app.get('/api/fresh')
        def anew():
            self.runs.append('fresh')
            return fresh(self.store, ('notes',), lambda: {'count': len(self.store.records())})

        @app.post('/api/write')
        def write(title: str = ''):
            if title:
                self.note(title)
            return {'written': True}

        @app.post('/api/chat')
        def chat():
            return {'chat': True}

        app.add_middleware(Door, store=self.store, token=TOKEN, port=8790)
        self.client = TestClient(app, raise_server_exceptions=False)

    def tearDown(self):
        self.client.close()
        self.store.close()
        self.temp.cleanup()

    def note(self, title):
        return self.store.put_note({'title': title, 'body': 'x', 'project': 'Deneme'}, write=False)

    def lines(self, *wanted):
        response = self.client.get('/api/answers', params=[('for', w) for w in wanted])
        self.assertEqual(response.status_code, 200)
        return {line['address']: line for line in map(json.loads, response.text.splitlines())}

    def test_only_this_computer_and_only_with_the_token_may_write(self):
        self.assertEqual(self.client.get('/api/plain', headers={'host': 'kotu.example'}).status_code, 403)
        self.assertEqual(self.client.get('/api/plain', headers={'origin': 'https://kotu.example'}).status_code, 403)
        self.assertEqual(self.client.get('/api/plain', headers={'origin': 'http://127.0.0.1:8790'}).status_code, 200)
        self.assertEqual(self.client.post('/api/write').json(), {'error': 'Missing local write token'})
        self.assertEqual(self.client.post('/api/write', headers={'X-GabiOS-Token': 'yanlis'}).status_code, 403)
        self.assertEqual(self.client.post('/api/write', headers={'X-GabiOS-Token': TOKEN}).json(), {'written': True})
        self.assertEqual(self.client.post('/api/chat').json(), {'chat': True})

    def test_a_current_answer_comes_from_memory_and_a_changed_one_does_not(self):
        self.note('Bir')
        first = self.client.get('/api/titles?prefix=B')
        again = self.client.get('/api/titles?prefix=B')
        self.assertEqual((first.json(), again.json(), self.runs), ({'titles': ['Bir']}, {'titles': ['Bir']}, ['B']))
        self.assertEqual(again.headers['content-type'], 'application/json')
        same = self.client.get('/api/titles?prefix=B', headers={'If-None-Match': again.headers['etag']})
        self.assertEqual((same.status_code, same.content), (304, b''))
        self.note('Beş')
        self.assertEqual(self.client.get('/api/titles?prefix=B').json(), {'titles': ['Beş', 'Bir']})

    def test_a_change_that_leaves_an_answer_alone_costs_no_download(self):
        self.note('Bir')
        tag = self.client.get('/api/titles?prefix=B').headers['etag']
        self.note('Zil')
        response = self.client.get('/api/titles?prefix=B', headers={'If-None-Match': tag})
        self.assertEqual((response.status_code, self.runs), (304, ['B', 'B']))

    def test_several_answers_in_one_request(self):
        self.note('Bir')
        self.client.get('/api/titles?prefix=B')
        got = self.lines('/api/titles?prefix=B', '/api/titles?prefix=%C3%87', '/api/plain', '/api/missing', '/api/broken', '/api/events', '/index.html')
        self.assertEqual(got['/api/titles?prefix=B']['data'], {'titles': ['Bir']})
        self.assertEqual(got['/api/titles?prefix=B']['built'], {'notes': self.store.version('notes')})
        self.assertEqual(got['/api/titles?prefix=%C3%87']['data'], {'titles': []})
        self.assertEqual((got['/api/plain']['data'], got['/api/plain']['built']), ({'plain': True}, None))
        self.assertEqual((got['/api/missing']['status'], got['/api/missing']['error']), (404, {'detail': 'Kayıt bulunamadı'}))
        self.assertEqual([got[a]['status'] for a in ('/api/broken', '/api/events', '/index.html')], [500, 404, 404])
        self.assertEqual(self.runs, ['B', 'Ç'])

    def test_a_page_that_already_has_the_answer_gets_only_a_word(self):
        self.note('Bir')
        tag = self.client.get('/api/titles?prefix=B').headers['etag'].strip('"')
        kept, fresh = f'/api/titles?prefix=B#{tag}', '/api/titles?prefix=B#eski'
        line = self.lines(kept)['/api/titles?prefix=B']
        self.assertTrue(line['same'])
        self.assertNotIn('data', line)
        self.assertIn('data', self.lines(fresh)['/api/titles?prefix=B'])

    def test_a_write_says_which_data_it_moved(self):
        key = {'X-GabiOS-Token': TOKEN}
        self.assertEqual(self.client.post('/api/write', headers=key).headers['x-gabios-moved'], '')
        moved = dict(part.split('=') for part in self.client.post('/api/write?title=Bir', headers=key).headers['x-gabios-moved'].split())
        self.assertEqual(int(moved['notes']), self.store.version('notes'))
        self.assertNotIn('conversations', moved)
        self.assertNotIn('x-gabios-moved', self.client.get('/api/plain').headers)

    def test_an_answer_made_anew_still_tells_what_it_rests_on(self):
        self.note('Bir')
        first, again = self.lines('/api/fresh')['/api/fresh'], self.lines('/api/fresh')['/api/fresh']
        self.assertEqual((first['data'], first['built']), ({'count': 1}, {'notes': self.store.version('notes')}))
        self.assertEqual((first['etag'], self.runs), (again['etag'], ['fresh', 'fresh']))
        self.assertTrue(self.lines(f"/api/fresh#{first['etag']}")['/api/fresh']['same'])

    def test_an_open_page_hears_which_data_changed(self):
        class Page:
            gone = False

            async def is_disconnected(self):
                return self.gone

        async def listen():
            page = Page()
            stream = events(self.store, page, lambda: {'phase': 'hazır'}).body_iterator
            first = [await anext(stream), await anext(stream)]
            before = self.store.version('notes')
            waiting = asyncio.ensure_future(anext(stream))
            await asyncio.sleep(0.05)
            await asyncio.get_running_loop().run_in_executor(None, self.note, 'Bir')
            news = await asyncio.wait_for(waiting, 5)
            page.gone = True
            await stream.aclose()
            return first, before, news

        first, before, news = asyncio.run(listen())
        self.assertTrue(first[0].startswith('event: data\n'))
        self.assertEqual(first[1], 'event: status\ndata: {"phase": "hazır"}\n\n')
        moved = json.loads(news.split('data: ', 1)[1])['versions']
        self.assertGreater(moved['notes'], before)
        self.assertEqual(moved['notes'], self.store.version('notes'))
        self.assertFalse(self.store.listeners)


if __name__ == '__main__':
    unittest.main()

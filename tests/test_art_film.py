"""Films of the drawings: what is missing, what is kept, what is refused. No browser is started."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import art_film, day_art
from backend.core import Store

WEBM = b'\x1aE\xdf\xa3 film'
WEBP = b'RIFF....WEBP still'


class ArtFilmTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / 'data', Path(self.temp.name) / 'vault')
        with patch('threading.Thread.start'):
            art_film.setup(self.store)
            day_art.setup(self.store)
        for day, svg in (('2026-10-20', '<svg><rect/></svg>'), ('2026-10-21', '<svg><animate/></svg>'), ('2026-10-22', '')):
            self.store.db.execute("INSERT INTO day_art(day,revision,status,title,caption,plan,svg,error,models,cost,created,updated) "
                                  "VALUES(?,1,'ready','Ad','','{}',?,'','',0,'x','x')", (day, svg))
        self.store.db.commit()
        app = FastAPI()
        app.include_router(art_film.router)
        app.include_router(day_art.router)
        self.client = TestClient(app)

    def tearDown(self):
        self.client.close()
        self.store.close()
        self.temp.cleanup()

    def test_every_drawing_is_filmed_once_and_a_new_revision_again(self):
        self.assertEqual(self.client.get('/api/day-art/films/next').json(),
                         {'day': '2026-10-21', 'revision': 1, 'want': ['still', 'mini', 'film'], 'url': '/api/day-art/2026-10-21.svg?v=1'})
        for kind, data in (('still', WEBP), ('mini', WEBM), ('film', WEBM)):
            self.assertEqual(self.client.put(f'/api/day-art/films/2026-10-21/1/{kind}', content=data).status_code, 200)
        # A picture that does not move needs only a still.
        self.assertEqual(self.client.get('/api/day-art/films/next').json()['want'], ['still'])
        self.client.put('/api/day-art/films/2026-10-20/1/still', content=WEBP)
        self.assertEqual(self.client.get('/api/day-art/films/next').json(), {})
        art = self.client.get('/api/day-art/2026-10-21').json()['art']
        self.assertEqual((art['film'], art['mini'], art['still']), tuple(f'/api/day-art/films/2026-10-21-r1.{e}' for e in ('webm', 'mini.webm', 'webp')))
        answer = self.client.get(art['film'], headers={'Range': 'bytes=0-3'})
        self.assertEqual((answer.status_code, answer.content, answer.headers['content-type']), (206, WEBM[:4], 'video/webm'))
        self.assertIn('immutable', answer.headers['cache-control'])
        self.assertIsNone(self.client.get('/api/day-art/2026-10-20').json()['art']['film'])
        # Drawn again: the old films make room for the new ones.
        self.store.db.execute("UPDATE day_art SET revision=2 WHERE day='2026-10-21'")
        self.store.db.commit()
        self.assertIsNone(self.client.get('/api/day-art/2026-10-21').json()['art']['film'])
        self.client.put('/api/day-art/films/2026-10-21/2/film', content=WEBM)
        self.assertEqual(sorted(p.name for p in art_film.folder().iterdir()),
                         ['2026-10-20-r1.webp', '2026-10-21-r1.mini.webm', '2026-10-21-r1.webp', '2026-10-21-r2.webm'])
        # The folder is the only record: a restart knows what is there.
        with patch('threading.Thread.start'):
            art_film.setup(self.store)
        self.assertEqual(art_film.missing(), [('2026-10-21', 2, ['still', 'mini'])])

    def test_only_films_get_in_and_only_known_names_get_out(self):
        self.assertEqual(self.client.put('/api/day-art/films/2026-10-21/1/film', content=b'<html>').status_code, 422)
        self.assertEqual(self.client.put('/api/day-art/films/2026-10-21/1/other', content=WEBM).status_code, 404)
        self.assertEqual(self.client.put('/api/day-art/films/..%5Cx/1/film', content=WEBM).status_code, 400)
        for name in ('2026-10-21-r1.webm', 'gabios.sqlite', '..%2Fapi-token.txt'):
            self.assertEqual(self.client.get(f'/api/day-art/films/{name}').status_code, 404)

    def test_a_drawing_that_cannot_be_filmed_does_not_block_the_others(self):
        self.client.post('/api/day-art/films/2026-10-21/1/failed', content='EncodingError')
        self.assertEqual(self.client.get('/api/day-art/films/next').json()['day'], '2026-10-20')
        self.assertIn('EncodingError', art_film.STATE['last_error'])

    def test_without_a_browser_nothing_is_started(self):
        with patch.object(art_film, 'browser', return_value=None), patch('subprocess.Popen') as start:
            art_film.film_all()
        start.assert_not_called()


if __name__ == '__main__':
    unittest.main()

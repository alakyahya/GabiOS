import base64
import io
import tempfile
import unittest
from pathlib import Path
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
from backend.core import Store
from backend import day_covers

class DayCoversTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.store=Store(self.root/'data',self.root/'vault');day_covers.setup(self.store)
        app=FastAPI();app.include_router(day_covers.router);self.client=TestClient(app)
    def tearDown(self):
        self.client.close();self.store.close();self.temp.cleanup()
    def payload(self,revision=0):
        buffer=io.BytesIO();Image.new('RGB',(64,32),(40,90,140)).save(buffer,'PNG')
        return {'filename':'../outside.png','data':'data:image/png;base64,'+base64.b64encode(buffer.getvalue()).decode(),'expectedRevision':revision}
    def test_copy_persists_and_clear_preserves_original_and_revisions(self):
        first=self.client.post('/api/day-covers/2026-09-30',json=self.payload()).json()
        self.assertEqual(first['revision'],1);self.assertEqual(first['cover']['filename'],'outside.png')
        self.assertEqual(self.client.get(first['cover']['url']).headers['content-type'],'image/webp')
        self.assertEqual(len(list((self.store.base/'day-covers/originals').iterdir())),1)
        self.assertFalse((self.store.base/'outside.png').exists())
        self.assertEqual(self.client.post('/api/day-covers/2026-09-30',json=self.payload()).status_code,409)
        cleared=self.client.post('/api/day-covers/2026-09-30/clear',json={'expectedRevision':1}).json()
        self.assertIsNone(cleared['cover']);self.assertEqual(cleared['revision'],2)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM day_cover_revisions').fetchone()[0],2)
        self.assertEqual(self.client.get(first['cover']['url']).status_code,200)
        self.store.close();self.store=Store(self.root/'data',self.root/'vault');day_covers.setup(self.store)
        self.assertEqual(self.client.get('/api/day-covers/2026-09-30').json()['revision'],2)
    def test_invalid_format_fake_image_date_and_media_paths_rejected(self):
        payload=self.payload();payload['data']='data:image/svg+xml;base64,AAAA'
        self.assertEqual(self.client.post('/api/day-covers/2026-09-30',json=payload).status_code,422)
        payload['data']='data:image/png;base64,AAAA'
        self.assertEqual(self.client.post('/api/day-covers/2026-09-30',json=payload).status_code,422)
        self.assertEqual(self.client.get('/api/day-covers/2026-02-30').status_code,400)
        self.assertEqual(self.client.get('/api/day-covers/media/missing.webp').status_code,404)

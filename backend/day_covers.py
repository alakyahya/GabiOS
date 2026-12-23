"""User-selected day covers. Local copies, revision checks, no image generation."""
import base64
import binascii
import hashlib
import io
import json
import re
import warnings
from datetime import date
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool
from PIL import Image, ImageOps
from .core import now
from .readcache import answer

router = APIRouter(prefix='/api/day-covers')
STORE = None
MAX_BYTES = 8 * 1024 * 1024

def setup(store):
    global STORE
    STORE = store
    with store.lock:
        store.db.executescript('''CREATE TABLE IF NOT EXISTS day_covers(
            day TEXT PRIMARY KEY, revision INTEGER NOT NULL, data TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS day_cover_revisions(
            day TEXT, revision INTEGER, data TEXT, at TEXT, PRIMARY KEY(day,revision));''')
        store.db.commit()
        store.watch('day_covers')

def valid_day(day):
    try:
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', day):raise ValueError()
        date.fromisoformat(day)
    except ValueError:raise HTTPException(400,'Geçerli bir YYYY-AA-GG günü gerekli.')

def state(day):
    valid_day(day)
    row=STORE.reader().execute('SELECT revision,data FROM day_covers WHERE day=?',(day,)).fetchone()
    return {'day':day,'revision':row['revision'] if row else 0,'cover':json.loads(row['data']) if row else None}

def save(day,expected,cover):
    valid_day(day)
    if isinstance(expected,bool) or not isinstance(expected,int):raise HTTPException(422,'expectedRevision gerekli.')
    with STORE.lock:
        current=state(day)
        if expected != current['revision']:raise HTTPException(409,{'error':'Günün kapağı başka bir yerde değişti.','current':current})
        revision=expected+1
        raw=json.dumps(cover,ensure_ascii=False)
        STORE.db.execute('INSERT OR REPLACE INTO day_covers VALUES(?,?,?)',(day,revision,raw))
        STORE.db.execute('INSERT INTO day_cover_revisions VALUES(?,?,?,?)',(day,revision,raw,now()))
        STORE.db.commit()
        STORE.event('day_cover_changed',{'day':day,'revision':revision,'cover_id':cover['id'] if cover else None})
        return state(day)

def decode_image(payload):
    encoded=payload.get('data','')
    if not isinstance(encoded,str) or len(encoded)>MAX_BYTES*4//3+128:
        raise HTTPException(413,'En fazla 8 MB fotoğraf veya ekran görüntüsü seçebilirsin.')
    match=re.fullmatch(r'data:image/(png|jpeg|webp);base64,([A-Za-z0-9+/=\r\n]+)',encoded)
    if not match:raise HTTPException(422,'PNG, JPEG veya WebP görseli gerekli.')
    try:raw=base64.b64decode(match[2],validate=True)
    except (ValueError,binascii.Error):raise HTTPException(422,'Görsel verisi okunamadı.')
    if len(raw)>MAX_BYTES:raise HTTPException(413,'Görsel 8 MB sınırını aşıyor.')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error',Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as image:
                if image.format not in ('PNG','JPEG','WEBP'):raise ValueError()
                if image.width*image.height>20_000_000:raise ValueError()
                image.load()
                thumbnail=ImageOps.exif_transpose(image).convert('RGB')
                thumbnail.thumbnail((2048,2048))
                out=io.BytesIO();thumbnail.save(out,format='WEBP',quality=90)
                extension={'PNG':'png','JPEG':'jpg','WEBP':'webp'}[image.format]
                return raw,out.getvalue(),extension,thumbnail.width,thumbnail.height
    except (OSError,ValueError,Image.DecompressionBombError,Image.DecompressionBombWarning):
        raise HTTPException(422,'Görsel açılamadı veya boyutları çok büyük.')

@router.get('/media/{identifier}.webp')
def media(identifier:str):
    if not re.fullmatch('[0-9a-f]{64}',identifier):raise HTTPException(404,'Kapak bulunamadı.')
    path=STORE.base/'day-covers'/f'{identifier}.webp'
    if not path.is_file():raise HTTPException(404,'Kapak bulunamadı.')
    return FileResponse(path,media_type='image/webp',headers={'Cache-Control':'private, max-age=86400'})

@router.get('')
def list_covers():
    return {'items':[{'day':r['day'],'revision':r['revision'],'cover':json.loads(r['data'])}
                     for r in STORE.reader().execute("SELECT * FROM day_covers WHERE data<>'null'")]}

@router.get('/{day}')
def get_cover(day:str):
    valid_day(day)
    return answer(STORE,('day-cover',day),('day_covers',),lambda:state(day))

@router.post('/{day}')
async def choose_cover(day:str,request:Request):
    valid_day(day)
    if int(request.headers.get('content-length','0') or 0)>MAX_BYTES*4//3+2048:
        raise HTTPException(413,'En fazla 8 MB görsel kabul edilir.')
    payload=await request.json()
    # Image decoding and the store lock are blocking; keep them off the event loop.
    return await run_in_threadpool(store_cover,day,payload)

def store_cover(day,payload):
    if not isinstance(payload,dict):raise HTTPException(422,'Görsel bilgisi gerekli.')
    expected=payload.get('expectedRevision')
    if isinstance(expected,bool) or not isinstance(expected,int):raise HTTPException(422,'expectedRevision gerekli.')
    filename=payload.get('filename','')
    caption=payload.get('caption','')
    if not isinstance(filename,str) or len(filename)>250 or not isinstance(caption,str) or len(caption)>500:
        raise HTTPException(422,'Dosya adı veya açıklama çok uzun.')
    raw,thumbnail,extension,width,height=decode_image(payload)
    identifier=hashlib.sha256(raw).hexdigest()
    # Storage is content-addressed inside owned data. File names never become paths.
    with STORE.lock:
        current=state(day)
        if payload.get('expectedRevision')!=current['revision']:
            raise HTTPException(409,{'error':'Kapak değişti; güncel sürümü inceleyip tekrar seç.','current':current})
        folder=STORE.base/'day-covers';originals=folder/'originals';originals.mkdir(parents=True,exist_ok=True)
        original=originals/f'{identifier}.{extension}'
        target=folder/f'{identifier}.webp'
        if not original.exists():original.write_bytes(raw)
        if not target.exists():target.write_bytes(thumbnail)
        return save(day,payload.get('expectedRevision'),{'id':identifier,'filename':Path(filename.replace('\\','/')).name,
            'caption':caption.strip(),'width':width,'height':height,'url':f'/api/day-covers/media/{identifier}.webp',
            'selectedAt':now(),'origin':'user_selected'})

@router.post('/{day}/clear')
async def clear_cover(day:str,request:Request):
    payload=await request.json()
    if not isinstance(payload,dict):raise HTTPException(422,'Kapak bilgisi gerekli.')
    return await run_in_threadpool(save,day,payload.get('expectedRevision'),None)

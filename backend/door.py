"""The way in: only this computer's own pages and agents get through, and what is already known is answered at once.

An answer that is still current never waits for a worker thread. A screen asks for everything it shows in one request
(/api/answers), and an open page hears which data changed (/api/events) and asks again only for the answers behind it.
"""
import asyncio
import json
import logging
import secrets
from urllib.parse import parse_qsl, unquote

from fastapi.responses import JSONResponse, StreamingResponse

from . import readcache

LOG = logging.getLogger('gabios')
HOSTS = ('127.0.0.1', 'localhost', 'testserver')
OPEN_WRITES = ('/api/chat', '/api/show')  # Ollama clients speak their own protocol and cannot send a token
MANY = 80
TOGETHER = 3  # answers are mostly interpreter work; more at once only makes each one slower


class Door:
    """Outermost layer of the service, in plain ASGI: a request from memory costs well under a millisecond."""

    def __init__(self, app, store, token, port):
        self.app, self.store, self.token = app, store, token
        self.origins = (f'http://127.0.0.1:{port}', f'http://localhost:{port}')

    def refusal(self, method, path, headers):
        if headers.get(b'host', b'').decode('latin-1').split(':')[0] not in HOSTS:
            return 'Only loopback access is supported'
        origin = headers.get(b'origin', b'').decode('latin-1')
        if origin and origin not in self.origins:
            return 'Origin not allowed'
        writes = method in ('POST', 'PATCH', 'PUT', 'DELETE') and path.startswith('/api/') and path not in OPEN_WRITES
        if writes and not secrets.compare_digest(headers.get(b'x-gabios-token', b''), self.token.encode()):
            return 'Missing local write token'
        return None

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        method, path, headers = scope['method'], scope['path'], dict(scope['headers'])
        refused = self.refusal(method, path, headers)
        if refused:
            return await JSONResponse({'error': refused}, status_code=403)(scope, receive, send)
        if not path.startswith('/api/'):
            return await self.app(scope, receive, send)
        if method != 'GET':
            return await self.app(scope, receive, self.telling(send))
        if path == '/api/answers':
            return await self.several(scope, send)
        where = scope['raw_path'].decode('latin-1') + ('?' + scope['query_string'].decode('latin-1') if scope['query_string'] else '')
        tag = headers.get(b'if-none-match', b'').decode('latin-1').strip('"')
        made = readcache.ready(self.store, where)
        if made is None:
            readcache.address.set(where)
            readcache.known.set(tag or None)
            return await self.app(scope, receive, send)
        same = tag == made.value[1]
        body = b'' if same else made.value[0]
        head = [(k.lower().encode(), v.encode()) for k, v in readcache.headers(made).items()]
        if not same:
            head += [(b'content-type', b'application/json'), (b'content-length', str(len(body)).encode())]
        await send({'type': 'http.response.start', 'status': 304 if same else 200, 'headers': head})
        await send({'type': 'http.response.body', 'body': body})

    def telling(self, send):
        """A write says which change counts it moved, so the page that made it asks again at once, and only for what it touched."""
        before = counts(self.store)

        async def tell(message):
            if message['type'] == 'http.response.start':
                moved = ' '.join(f'{name}={count}' for name, count in counts(self.store).items() if before.get(name) != count)
                message = {**message, 'headers': [*message['headers'], (b'x-gabios-moved', moved.encode())]}
            await send(message)
        return tell

    async def several(self, scope, send):
        """One line per address: those in memory first, the others as they are finished. 'address#tag' says what the page has."""
        wanted = [value.partition('#')[::2] for name, value in parse_qsl(scope['query_string'].decode('latin-1')) if name == 'for'][:MANY]
        await send({'type': 'http.response.start', 'status': 200, 'headers': [(b'content-type', b'application/x-ndjson; charset=utf-8'), (b'cache-control', b'no-store')]})
        lines, waiting = [], []
        for where, tag in wanted:
            made = readcache.ready(self.store, where)
            if made:
                lines.append(_line(where, tag, made.value[1], dict(zip(made.tables, made.counts)), made.value[0]))
            else:
                waiting.append((where, tag))
        await send({'type': 'http.response.body', 'body': b''.join(lines), 'more_body': bool(waiting)})
        if not waiting:
            return
        turn = asyncio.Semaphore(TOGETHER)

        async def one(where, tag):
            async with turn:
                return await self.ask(scope, where, tag)

        tasks = [asyncio.create_task(one(where, tag)) for where, tag in waiting]
        try:
            for done in asyncio.as_completed(tasks):
                await send({'type': 'http.response.body', 'body': await done, 'more_body': True})
            await send({'type': 'http.response.body', 'body': b'', 'more_body': False})
        finally:
            for task in tasks:
                task.cancel()

    async def ask(self, scope, where, tag=''):
        """What the service answers to a GET for this address, as a line of `several`."""
        if not where.startswith('/api/') or where.startswith(('/api/answers', '/api/events')):
            return _line(where, tag, error='Bulunamadı', status=404)
        path, _, query = where.partition('?')
        inner = {**scope, 'path': unquote(path), 'raw_path': path.encode('latin-1', 'replace'), 'query_string': query.encode('latin-1', 'replace')}
        readcache.address.set(where)
        readcache.known.set(None)
        got = {'status': 500, 'headers': {}, 'body': []}

        async def receive():
            return {'type': 'http.request', 'body': b'', 'more_body': False}

        async def send(message):
            if message['type'] == 'http.response.start':
                got.update(status=message['status'], headers=dict(message['headers']))
            else:
                got['body'].append(message.get('body', b''))

        try:
            await self.app(inner, receive, send)
        except Exception:
            LOG.exception('answer failed: %s', path)
            return _line(where, tag, error='Yerel servis isteği tamamlayamadı. Servis günlüğüne bakın.', status=500)
        head, body = got['headers'], b''.join(got['body'])
        if not head.get(b'content-type', b'').startswith(b'application/json'):
            return _line(where, tag, error='Bu adres toplu istekle okunamaz.', status=415)
        if got['status'] != 200:
            return _line(where, tag, error=json.loads(body), status=got['status'])
        counts = dict(part.split('=') for part in head.get(b'x-gabios-built', b'').decode().split())
        return _line(where, tag, head.get(b'etag', b'').decode().strip('"'), {k: int(v) for k, v in counts.items()} or None, body)


def _line(where, tag, etag='', built=None, body=b'null', error=None, status=200):
    head = {'address': where}
    if error is not None:
        head.update(status=status, error=error)
        return json.dumps(head, ensure_ascii=False).encode('utf-8') + b'\n'
    head.update(etag=etag, built=built)
    if etag and etag == tag:
        return json.dumps({**head, 'same': True}, ensure_ascii=False).encode('utf-8') + b'\n'
    return json.dumps(head, ensure_ascii=False)[:-1].encode('utf-8') + b',"data":' + body + b'}\n'


def counts(store):
    names = list(store.versions)
    return {'@day': store.version('@day'), **{name: store.version(name) for name in names}}


def events(store, request, status):
    """Server-sent events. 'data' carries the change counts that moved; 'status' how the scan is going, once it takes longer."""
    async def stream():
        loop, changed = asyncio.get_running_loop(), asyncio.Event()

        def wake():
            try:
                loop.call_soon_threadsafe(changed.set)
            except RuntimeError:  # the service is closing
                pass

        def event(name, value):
            return f'event: {name}\ndata: {json.dumps(value, ensure_ascii=False)}\n\n'

        store.listeners.add(wake)
        try:
            seen, told, since = counts(store), status(), None
            yield event('data', {'born': store.born, 'versions': seen})
            yield event('status', told)
            while not await request.is_disconnected():
                try:
                    await asyncio.wait_for(changed.wait(), 25 if since is None else 1.5)
                    await asyncio.sleep(0.04)  # writes come in groups
                except asyncio.TimeoutError:
                    pass
                changed.clear()  # before reading the counts, so nothing is missed
                now = counts(store)
                moved, seen = {k: v for k, v in now.items() if seen.get(k) != v}, now
                if moved:
                    yield event('data', {'born': store.born, 'versions': moved})
                fresh, working = status(), store.status.get('running')
                since = (since or loop.time()) if working else None
                if fresh != told and (not working or loop.time() - since >= 1.4):
                    told = fresh
                    yield event('status', fresh)
                elif not moved:
                    yield ': \n\n'
        finally:
            store.listeners.discard(wake)
    return StreamingResponse(stream(), media_type='text/event-stream', headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})

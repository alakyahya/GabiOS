"""One way to ask Claude, two ways to pay for it.

1. Anthropic API key (ANTHROPIC_API_KEY or data/anthropic-api-key.txt), through the
   official SDK. When the key is out of credit, rate limited or rejected, it rests
   for an hour and requests move to option 2.
2. The local Claude Code CLI with the user's signed-in Claude session.

Calls are serialized: background jobs never compete with each other for the session.
Large jobs that can wait an hour go out as message batches (API key only), at half the price.
"""
import glob
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

# User choice: every call uses Opus 5.6, with no other model as a stand-in.
MODEL = 'claude-opus-5-6'
PRICE = (4.0, 20.0)  # list price per million input / output tokens
DATA = Path(__file__).resolve().parents[1] / 'data'
KEY_FILE = DATA / 'anthropic-api-key.txt'
STATE = {'key_resting_until': 0.0, 'key_reason': None, 'last_route': None, 'last_error': None, 'calls': 0, 'cost_usd': 0.0}
_call_lock = threading.Lock()
on_change = lambda: None  # set by day_art: an open settings page shows the calls and what they cost
_client = {'key': None, 'client': None}


class ClaudeError(RuntimeError):
    pass


class Declined(ClaudeError):
    """Claude does not want to answer this; asking again changes nothing."""


# ---- routes -----------------------------------------------------------------------
def api_key():
    key = os.environ.get('ANTHROPIC_API_KEY', '').strip()
    if not key and KEY_FILE.is_file():
        key = KEY_FILE.read_text(encoding='utf-8').strip()
    return key or None


def _version_key(path):
    for part in reversed(Path(path).parts):
        if re.fullmatch(r'\d+\.\d+\.\d+', part):
            return tuple(int(x) for x in part.split('.'))
    return (0, 0, 0)


def find_cli():
    explicit = os.environ.get('GABIOS_CLAUDE_CLI')
    if explicit and Path(explicit).is_file():
        return explicit
    local = os.environ.get('LOCALAPPDATA', '')
    candidates = glob.glob(os.path.join(local, 'Claude-Data', '*', 'claude-code', '*', '*', 'claude.exe'))
    if candidates:
        return max(candidates, key=_version_key)
    return shutil.which('claude')


def routes():
    """Which ways of reaching Claude are usable right now, in order of preference."""
    result = []
    if api_key() and time.time() >= STATE['key_resting_until']:
        result.append('api')
    if find_cli():
        result.append('session')
    return result


def status():
    key = api_key()
    resting = max(0, int(STATE['key_resting_until'] - time.time()))
    return {
        'api_key': 'configured' if key else 'missing',
        'api_key_resting_seconds': resting if key else 0,
        'api_key_reason': STATE['key_reason'] if resting else None,
        'session': 'available' if find_cli() else 'missing',
        'routes': routes(), 'last_route': STATE['last_route'], 'last_error': STATE['last_error'],
        'calls': STATE['calls'], 'cost_usd': round(STATE['cost_usd'], 4),
    }


# ---- API key route ----------------------------------------------------------------
def _sdk():
    import anthropic  # takes seconds and 40 MB, and most days nobody asks for it
    key = api_key()
    if _client['key'] != key:
        _client.update(key=key, client=anthropic.Anthropic(api_key=key, max_retries=2))
    return _client['client']


def _rest_key(reason):
    STATE['key_resting_until'] = time.time() + 3600
    STATE['key_reason'] = reason


@contextmanager
def _api_errors():
    """A key that cannot serve rests for an hour, and the caller takes another route."""
    import anthropic
    try:
        yield
    except anthropic.AuthenticationError:
        _rest_key('API anahtarı reddedildi')
        raise _Reroute()
    except anthropic.PermissionDeniedError:
        _rest_key('API anahtarının bu modele izni yok')
        raise _Reroute()
    except anthropic.RateLimitError:
        _rest_key('API kullanım sınırına ulaşıldı')
        raise _Reroute()
    except anthropic.BadRequestError as error:
        text = str(error).lower()
        if 'credit' in text or 'billing' in text or 'balance' in text:
            _rest_key('API kredisi bitti')
            raise _Reroute()
        if 'retention' in text:
            # Opus 5.6 is refused to organizations without 30-day data retention.
            _rest_key('Kuruluşun veri saklama ayarı bu modele izin vermiyor')
            raise _Reroute()
        raise ClaudeError(f'API isteği reddedildi: {str(error)[:200]}')
    except (anthropic.APIConnectionError, anthropic.InternalServerError, anthropic.OverloadedError) as error:
        STATE['last_error'] = str(error)[:200]
        raise _Reroute()


def _params(prompt, system, model, effort, max_tokens):
    params = dict(model=model, max_tokens=max_tokens, system=system, messages=[{'role': 'user', 'content': prompt}])
    if effort:
        params['output_config'] = {'effort': effort}
    return params


def _read(message, price):
    """The answer's text and what it cost."""
    cost = (message.usage.input_tokens * price[0] + message.usage.output_tokens * price[1]) / 1e6
    problem = {'refusal': Declined('Claude bu isteği reddetti.'), 'max_tokens': ClaudeError('Claude yanıtı uzunluk sınırında kesildi.')}.get(message.stop_reason)
    if problem:
        STATE['cost_usd'] += cost  # an unusable answer is billed all the same
        raise problem
    return ''.join(block.text for block in message.content if block.type == 'text'), cost


def _via_api(prompt, system, model, effort, max_tokens):
    client = _sdk()
    with _api_errors():
        with client.messages.stream(**_params(prompt, system, model, effort, max_tokens)) as stream:
            message = stream.get_final_message()
    return _read(message, PRICE)


class _Reroute(Exception):
    pass


# ---- message batches --------------------------------------------------------------
BATCH_PRICE = (PRICE[0] / 2, PRICE[1] / 2)


def batches_usable():
    """Batches need the API key; the signed-in session has no such thing."""
    return bool(api_key()) and time.time() >= STATE['key_resting_until']


def batch_open(requests, effort='medium', max_tokens=48000):
    """Send {id: (prompt, system)} as one batch; answers arrive together, usually within the hour."""
    try:
        with _api_errors():
            batch = _sdk().messages.batches.create(requests=[
                {'custom_id': key, 'params': _params(prompt, system, MODEL, effort, max_tokens)} for key, (prompt, system) in requests.items()])
    except _Reroute:
        raise ClaudeError(STATE['key_reason'] or STATE['last_error'] or 'API kullanılamadı')
    return batch.id


def batch_answers(batch_id):
    """None while the batch runs, afterwards {id: (text, cost) or ClaudeError}. Failed requests are not billed."""
    try:
        with _api_errors():
            if _sdk().messages.batches.retrieve(batch_id).processing_status != 'ended':
                return None
            results = list(_sdk().messages.batches.results(batch_id))
    except _Reroute:
        raise ClaudeError(STATE['key_reason'] or STATE['last_error'] or 'API kullanılamadı')
    answers = {}
    for item in results:
        if item.result.type == 'succeeded':
            try:
                answers[item.custom_id] = _read(item.result.message, BATCH_PRICE)
                STATE['calls'] += 1
                STATE['cost_usd'] += answers[item.custom_id][1]
            except ClaudeError as error:
                answers[item.custom_id] = error
        else:
            detail = getattr(getattr(getattr(item.result, 'error', None), 'error', None), 'message', '')
            answers[item.custom_id] = ClaudeError({'canceled': 'İptal edildi.', 'expired': 'Zamanında işlenemedi.'}.get(item.result.type, detail[:200] or 'İstek tamamlanamadı.'))
    return answers


def batch_cancel(batch_id):
    try:
        with _api_errors():
            _sdk().messages.batches.cancel(batch_id)
    except _Reroute:
        raise ClaudeError(STATE['key_reason'] or STATE['last_error'] or 'API kullanılamadı')


# ---- Claude session route ---------------------------------------------------------
def _via_session(prompt, system, model, effort, timeout):
    cli = find_cli()
    if not cli:
        raise ClaudeError('Claude Code bulunamadı. Claude masaüstü uygulamasının kurulu ve oturumun açık olması gerekiyor.')
    args = [cli, '-p', '--model', model, '--output-format', 'json', '--system-prompt', system,
            '--tools', '', '--strict-mcp-config', '--disable-slash-commands', '--no-session-persistence', '--setting-sources', '']
    if effort:
        args += ['--effort', effort]
    env = {k: v for k, v in os.environ.items() if k not in ('ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN')}
    flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
    with tempfile.TemporaryDirectory(prefix='gabios-claude-') as cwd:
        try:
            proc = subprocess.run(args, input=prompt, capture_output=True, text=True, encoding='utf-8', timeout=timeout, cwd=cwd, env=env, creationflags=flags)
        except subprocess.TimeoutExpired:
            raise ClaudeError('Claude zamanında yanıt vermedi.')
    try:
        data = json.loads(proc.stdout)
    except ValueError:
        detail = (proc.stderr or proc.stdout or '').strip()[:300]
        raise ClaudeError('Claude oturumu yanıt vermedi. ' + (detail or 'Claude uygulamasında oturumun açık olduğundan emin ol.'))
    if data.get('is_error') or data.get('subtype', 'success') != 'success':
        raise ClaudeError(str(data.get('result') or 'Claude isteği tamamlanamadı.')[:300])
    if data.get('stop_reason') == 'refusal':
        raise Declined('Claude bu isteği reddetti.')
    return data.get('result') or '', float(data.get('total_cost_usd') or 0)


# ---- public -----------------------------------------------------------------------
DEFAULT_EFFORT = 'medium'  # user choice


def ask(prompt, system, model, effort=DEFAULT_EFFORT, timeout=600, max_tokens=32000):
    """Return the text answer. API key first, Claude session when the key can't serve."""
    with _call_lock:
        last = None
        for route in routes() or ['session']:
            try:
                if route == 'api':
                    text, cost = _via_api(prompt, system, model, effort, max_tokens)
                else:
                    text, cost = _via_session(prompt, system, model, effort, timeout)
                STATE.update(last_route=route, last_error=None)
                STATE['calls'] += 1
                STATE['cost_usd'] += cost
                on_change()
                return text, cost
            except _Reroute:
                last = ClaudeError(STATE['key_reason'] or 'API kullanılamadı')
                continue
            except ClaudeError as error:
                STATE['last_error'] = str(error)
                on_change()
                raise
        STATE['last_error'] = str(last) if last else 'Claude ulaşılamadı'
        on_change()
        raise last or ClaudeError('Claude ulaşılamadı.')


def ask_json(prompt, system, model, effort=DEFAULT_EFFORT, timeout=300):
    text, cost = ask(prompt, system, model, effort=effort, timeout=timeout, max_tokens=16000)  # thinking counts toward the limit
    match = re.search(r'[\[{][\s\S]*[\]}]', text)
    if not match:
        raise ClaudeError('Claude yanıtında JSON bulunamadı.')
    try:
        return json.loads(match.group(0)), cost
    except ValueError as error:
        raise ClaudeError(f'Claude yanıtı geçerli JSON değil: {error}')

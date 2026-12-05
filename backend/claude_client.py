"""One way to ask Claude, two ways to pay for it.

1. Anthropic API key (ANTHROPIC_API_KEY or data/anthropic-api-key.txt), through the
   official SDK. When the key is out of credit, rate limited or rejected, it rests
   for an hour and requests move to option 2.
2. The local Claude Code CLI with the user's signed-in Claude session.

Calls are serialized: background jobs never compete with each other for the session.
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
from pathlib import Path

import anthropic

DATA = Path(__file__).resolve().parents[1] / 'data'
KEY_FILE = DATA / 'anthropic-api-key.txt'
STATE = {'key_resting_until': 0.0, 'key_reason': None, 'last_route': None, 'last_error': None, 'calls': 0, 'cost_usd': 0.0}
_call_lock = threading.Lock()
_client = {'key': None, 'client': None}


class ClaudeError(RuntimeError):
    pass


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
    key = api_key()
    if _client['key'] != key:
        _client.update(key=key, client=anthropic.Anthropic(api_key=key, max_retries=2))
    return _client['client']


def _rest_key(reason):
    STATE['key_resting_until'] = time.time() + 3600
    STATE['key_reason'] = reason


def _via_api(prompt, system, model, effort, max_tokens):
    client = _sdk()
    kwargs = dict(model=model, max_tokens=max_tokens, system=system, messages=[{'role': 'user', 'content': prompt}])
    if effort:
        kwargs['output_config'] = {'effort': effort}
    try:
        if model.startswith(('claude-sonnet-5-5', 'claude-opus-5')):
            # Policy declines are re-run server-side on Anthropic's recommended model.
            with client.beta.messages.stream(betas=['server-side-fallback-2026-07-01'], fallbacks='default', **kwargs) as stream:
                message = stream.get_final_message()
        else:
            with client.messages.stream(**kwargs) as stream:
                message = stream.get_final_message()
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
        raise ClaudeError(f'API isteği reddedildi: {str(error)[:200]}')
    except (anthropic.APIConnectionError, anthropic.InternalServerError, anthropic.OverloadedError) as error:
        STATE['last_error'] = str(error)[:200]
        raise _Reroute()
    if message.stop_reason == 'refusal':
        raise ClaudeError('Claude bu isteği reddetti.')
    text = ''.join(block.text for block in message.content if block.type == 'text')
    usage = message.usage
    # List prices per million tokens for the two models this app uses.
    price = {'claude-haiku-5-5': (0.10, 0.50), 'claude-sonnet-5-5': (2.0, 10.0)}.get(model, (4.0, 20.0))
    cost = (usage.input_tokens * price[0] + usage.output_tokens * price[1]) / 1e6
    return text, cost


class _Reroute(Exception):
    pass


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
        raise ClaudeError('Claude bu isteği reddetti.')
    return data.get('result') or '', float(data.get('total_cost_usd') or 0)


# ---- public -----------------------------------------------------------------------
DEFAULT_EFFORT = 'medium'  # user choice: Haiku and Sonnet both run at medium effort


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
                return text, cost
            except _Reroute:
                last = ClaudeError(STATE['key_reason'] or 'API kullanılamadı')
                continue
            except ClaudeError as error:
                STATE['last_error'] = str(error)
                raise
        STATE['last_error'] = str(last) if last else 'Claude ulaşılamadı'
        raise last or ClaudeError('Claude ulaşılamadı.')


def ask_json(prompt, system, model, effort=DEFAULT_EFFORT, timeout=300):
    text, cost = ask(prompt, system, model, effort=effort, timeout=timeout, max_tokens=8000)
    match = re.search(r'[\[{][\s\S]*[\]}]', text)
    if not match:
        raise ClaudeError('Claude yanıtında JSON bulunamadı.')
    try:
        return json.loads(match.group(0)), cost
    except ValueError as error:
        raise ClaudeError(f'Claude yanıtı geçerli JSON değil: {error}')

"""First-run questions for a new GabiOS install. kurulum.bat runs this after Python packages and the interface are ready.

Every answer goes to an ignored file under data/, so nothing personal ever reaches the repository.
Run it again at any time to change the answers; existing answers are offered as defaults.
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'
PYTHON = ROOT / '.venv' / 'Scripts' / 'python.exe'


def read(name):
    try:
        return json.loads((DATA / name).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def write(name, value):
    DATA.mkdir(exist_ok=True)
    (DATA / name).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')


def ask(question, default=''):
    hint = f' [{default}]' if default else ''
    try:
        answer = input(f'{question}{hint}: ').replace('﻿', '').strip()
    except EOFError:
        answer = ''
    return answer or default


def yes(question, default=True):
    answer = ask(question + (' (E/h)' if default else ' (e/H)')).lower()
    return default if not answer else answer.startswith(('e', 'y'))


def main():
    print('\nGabiOS ilk ayarlar. Boş bırakırsan köşeli parantezdeki değer kullanılır.\n')

    profile = read('profile.json')
    name = ask('Arayüz sana nasıl hitap etsin?', profile.get('display_name', ''))
    write('profile.json', {**profile, 'display_name': name})

    paths = read('paths.json')
    default_workspace = paths.get('workspace') or str(Path.home() / 'GabiWorkspace')
    print('\nÇalışma alanı: işlerinin durduğu ana klasör. Dosyaların buradan kataloglanır; projeler konuşmalarından bulunur.')
    workspace = Path(ask('Çalışma alanı klasörü', default_workspace)).expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    default_vault = paths.get('vault') or str(workspace / 'Ai Hafıza' / 'Gabi')
    print('\nKasa: kalıcı kayıtların Markdown kopyası (Obsidian ile açılabilir).')
    vault = Path(ask('Kasa klasörü', default_vault)).expanduser()
    vault.mkdir(parents=True, exist_ok=True)
    write('paths.json', {**paths, 'workspace': str(workspace), 'vault': str(vault)})

    print('\nAjan bağlantısı: Codex, Gemini/Antigravity ve Hermes kuruluysa, GabiOS hafızasını kullanmaları için')
    print('ayarlarına MCP sunucusu ve kısa bir protokol eklenir. Var olan ayarların yedeği backups klasörüne alınır.')
    if yes('Ajan bağlantıları kurulsun mu?'):
        subprocess.run([str(PYTHON), str(ROOT / 'scripts' / 'install_adapters.py')], cwd=ROOT, check=False)
    print('\nClaude Code için ayrıca şu komutu bir kez çalıştırabilirsin:')
    print(f'  claude mcp add --scope user gabios -- "{PYTHON}" "{ROOT / "scripts" / "memory_mcp.py"}"')

    if yes('\nGabiOS, Windows oturumu açılınca kendiliğinden başlasın mı?'):
        subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
                        str(ROOT / 'scripts' / 'install_startup.ps1')], check=False)

    print('\nKurulum tamam. GabiOS\'u açmak için baslat.bat dosyasını çalıştır: http://127.0.0.1:8790')
    print('İlk açılışta konuşma geçmişin taranır; bilgisayarına göre birkaç dakika sürebilir.')
    print('Projelerin bulunması, Kâhya ve günün çizimi için isteğe bağlı Anthropic API anahtarını Sistem > Ayarlar ekranından girebilirsin.')


if __name__ == '__main__':
    sys.exit(main())

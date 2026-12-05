"""Read-only smoke against the running local service; no create/update/context calls.

Writes only a generated verification report in GabiOS data. Snapshot originals,
user workspace entities and native agent files are never opened or modified.
"""
import json
import sqlite3
import time
import urllib.parse
import urllib.request
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = 'http://127.0.0.1:8790'


def main():
    report = {'at': datetime.now(timezone.utc).isoformat(), 'read_only': True, 'routes': [], 'checks': [], 'warnings': []}
    def check(name, condition, details=None):
        report['checks'].append({'name': name, 'passed': bool(condition), 'details': details})
    def get(route):
        start = time.perf_counter()
        try:
            with urllib.request.urlopen(BASE + route, timeout=20) as response:
                raw = response.read()
                status = response.status
            data = json.loads(raw)
            report['routes'].append({'route': route, 'status': status, 'bytes': len(raw), 'seconds': round(time.perf_counter() - start, 4)})
            return data, len(raw)
        except Exception as error:
            report['routes'].append({'route': route, 'error': str(error), 'seconds': round(time.perf_counter() - start, 4)})
            return None, 0

    health, _ = get('/api/health')
    workspace, _ = get('/api/v2/workspace')
    for route in ('/api/v2/projects', '/api/v2/tasks', '/api/v2/people', '/api/v2/journal', '/api/v2/views',
                  '/api/v2/memory-health', '/api/v2/relationships', '/api/v2/search-status', '/api/v2/agent-activity',
                  '/api/v2/archived-memory', '/api/v2/archive'):
        get(route)
    check('All named routes reachable without generic-route shadowing', all(row.get('status') == 200 for row in report['routes']))
    if workspace:
        check('Working entities separated into typed collections', all(isinstance(workspace.get(key), list) for key in ('projects', 'tasks', 'people', 'journal', 'views')))
        if workspace['projects']:
            project = next((p for p in workspace['projects'] if p['title'] == 'GabiOS'), workspace['projects'][0])
            detail, _ = get('/api/v2/projects/' + urllib.parse.quote(project['id']))
            check('Project detail returns canonical entity and real sources', detail and detail.get('project', {}).get('id') == project['id'] and all(key in detail for key in ('tasks', 'notes', 'conversations', 'events')))
    bootstrap, bootstrap_bytes = get('/api/bootstrap')
    if bootstrap and bootstrap.get('notes'):
        largest = max(bootstrap['notes'], key=lambda note: note.get('sources_total', len(note.get('sources', []))))
        full, full_bytes = get('/api/notes/' + urllib.parse.quote(largest['id']))
        count = len(full.get('sources', [])) if full else 0
        check('Thin bootstrap preserves full provenance on demand', full and count == largest.get('sources_total', count) and count >= len(largest.get('sources', [])), {'full_sources': count, 'bootstrap_pointers': len(largest.get('sources', [])), 'full_record_bytes': full_bytes, 'bootstrap_bytes': bootstrap_bytes})
        if count > 100:
            check('Bootstrap excludes bulk provenance payload', len(largest.get('sources', [])) <= 2 and bootstrap_bytes < full_bytes)
        revisions, _ = get('/api/v2/memory/' + urllib.parse.quote(largest['id']) + '/revisions')
        check('Version list readable', isinstance(revisions, dict) and bool(revisions.get('revisions')))
    conversations, _ = get('/api/conversation-list?limit=3')
    if conversations:
        check('Conversation list metadata ready', conversations.get('metadata_pending') == 0, {'total_sessions': conversations.get('total'), 'pending': conversations.get('metadata_pending')})
        check('Conversation presentation selects nonempty snapshots', all(item.get('turn_count', 0) > 0 for item in conversations['items']))
        with closing(sqlite3.connect((ROOT / 'data/gabios.sqlite').resolve().as_uri() + '?mode=ro', uri=True)) as db:
            for item in conversations['items']:
                expected = db.execute('SELECT max(m.turn_count),count(*) FROM conversations c LEFT JOIN conversation_metadata m ON m.hash=c.hash WHERE c.agent=? AND c.session_id=?', (item['agent'], item['session_id'])).fetchone()
                check('Fullest selected snapshot matches persistent metadata', item['turn_count'] == expected[0] and item['snapshot_count'] == expected[1], {'agent': item['agent'], 'snapshots': expected[1]})
            if conversations['items']:
                item = conversations['items'][0]
                args = urllib.parse.urlencode({'agent': item['agent'], 'session_id': item['session_id']})
                captures, _ = get('/api/v2/conversation-captures?' + args)
                expected = db.execute('SELECT count(*) FROM conversations WHERE agent=? AND session_id=?', (item['agent'], item['session_id'])).fetchone()[0]
                check('Every stored snapshot available through capture listing', captures and captures['total'] == expected and captures.get('originals_preserved'))
    search, _ = get('/api/v2/search?' + urllib.parse.urlencode({'q': 'GabiOS', 'kind': 'record', 'project': 'GabiOS'}))
    check('Unified typed/scope search reachable', search and all(item['kind'] == 'record' and item.get('project') == 'GabiOS' for item in search.get('items', [])))
    file_search, _ = get('/api/v2/search?' + urllib.parse.urlencode({'q': 'hafıza', 'kind': 'file', 'limit': 3}))
    check('Original-language file previews and truthful status available', file_search and all(item.get('path') and item.get('file_status') for item in file_search.get('items', [])))
    status, _ = get('/api/v2/search-status')
    report['search_index'] = status
    if status and (status.get('running') or not status.get('ready')):
        report['warnings'].append('File search index is still incomplete; see truthful progress/error counters.')
    report['ok'] = all(row.get('status') == 200 for row in report['routes']) and all(check['passed'] for check in report['checks'])
    output = ROOT / 'data/v2-api-verification.json'
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'ok': report['ok'], 'checks': len(report['checks']), 'routes': len(report['routes']), 'warnings': report['warnings'], 'report': str(output), 'failed': [item for item in report['checks'] if not item['passed']]}, ensure_ascii=True))
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())

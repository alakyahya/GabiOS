"""One-time storage repair for GabiOS. Run only while the service is stopped.

1. gabios.sqlite: keeps one current snapshot per agent session. Every retired
   snapshot hash stays resolvable through conversation_aliases, so evidence
   references in records keep working. Record evidence is remapped and deduplicated.
2. calendar.sqlite and unified-search.sqlite are derived indexes: they are deleted
   and rebuilt by the service.
3. file-catalog.sqlite: drops rows of skipped technical folders and the text of
   generated/bulky files, then VACUUM.
4. vault-revisions: keeps the newest revisions per Markdown page.

The original gabios.sqlite is renamed (not deleted) until --finalize is given.
"""
import argparse
import json
import os
import sqlite3
import sys
import time
import urllib.request
import zlib
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get('GABIOS_DATA', ROOT / 'data'))
sys.path.insert(0, str(ROOT))


def log(*parts):
    print(time.strftime('%H:%M:%S'), *parts, flush=True)


def service_running():
    try:
        with urllib.request.urlopen('http://127.0.0.1:8790/api/health', timeout=2):
            return True
    except Exception:
        return False


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), sort_keys=True)


def source_key(s):
    if s.get('session_id') and s.get('quote'):
        return ('quote', s.get('agent', ''), s['session_id'], s['quote'])
    return ('raw', compact(s))


SKIP_TABLES = {'conversations', 'history_indexed', 'conversation_metadata'}
SKIP_PREFIXES = ('history_search', 'note_search', 'sqlite_')


def compact_conversations():
    old_path = DATA / 'gabios.sqlite'
    new_path = DATA / 'gabios.compact.sqlite'
    src = sqlite3.connect(old_path, timeout=60)
    src.row_factory = sqlite3.Row
    columns = {r[1] for r in src.execute('pragma table_info(conversations)')}
    if 'canonical' not in columns:
        log('gabios.sqlite zaten yeni şemada; atlandı.')
        src.close()
        return None
    log('WAL birleştiriliyor')
    src.execute('pragma wal_checkpoint(TRUNCATE)')
    new_path.unlink(missing_ok=True)
    dst = sqlite3.connect(new_path)
    dst.row_factory = sqlite3.Row
    dst.executescript('PRAGMA journal_mode=OFF;PRAGMA synchronous=OFF;')

    # Schema of every small table, copied as-is.
    copied = []
    for row in src.execute("select name,sql from sqlite_master where type='table' and sql is not null"):
        name = row['name']
        if name in SKIP_TABLES or name.startswith(SKIP_PREFIXES):
            continue
        dst.execute(row['sql'])
        copied.append(name)
    dst.executescript('''
      CREATE TABLE conversations(hash TEXT PRIMARY KEY,agent TEXT,session_id TEXT,title TEXT,cwd TEXT,created TEXT,messages TEXT,archive_path TEXT,project TEXT DEFAULT '',complete INTEGER DEFAULT 1,turn_count INTEGER DEFAULT 0,capture_id TEXT DEFAULT '',updated TEXT DEFAULT '',UNIQUE(agent,session_id));
      CREATE TABLE conversation_aliases(hash TEXT PRIMARY KEY,target TEXT NOT NULL);
      CREATE TABLE history_indexed(hash TEXT PRIMARY KEY);
      CREATE VIRTUAL TABLE note_search USING fts5(id UNINDEXED,title,body,project,tags,tokenize='unicode61');
      CREATE VIRTUAL TABLE history_search USING fts5(hash UNINDEXED,turn_idx UNINDEXED,agent UNINDEXED,session_id UNINDEXED,title,text,role UNINDEXED,tokenize='unicode61');
    ''')
    dst.execute('ATTACH DATABASE ? AS old', (str(old_path),))
    for name in copied:
        if name == 'events':
            # Scan bookkeeping is trimmed; user and agent events are kept.
            dst.execute("""insert into main.events select * from old.events where type not in ('scan_finished','memory_imported')
                           or id in (select id from old.events where type in ('scan_finished','memory_imported') order by id desc limit 300)""")
        else:
            dst.execute(f'insert into main."{name}" select * from old."{name}"')
    dst.commit()
    log('Küçük tablolar kopyalandı:', len(copied))

    # Choose one snapshot per session: complete first, then the longest, then the newest.
    best = {}
    total = 0
    for row in src.execute('select rowid,hash,agent,session_id,length(messages) size,substr(canonical,1,120) head from conversations'):
        total += 1
        key = (row['agent'], row['session_id'])
        score = ('"complete":true' in (row['head'] or ''), row['size'] or 0, row['rowid'])
        if key not in best or score > best[key][0]:
            best[key] = (score, row['hash'])
        if total % 2000 == 0:
            log('  taranan anlık görüntü', total)
    winners = {value[1]: key for key, value in best.items()}
    alias = {}
    for row in src.execute('select hash,agent,session_id from conversations'):
        target = best[(row['agent'], row['session_id'])][1]
        if row['hash'] != target:
            alias[row['hash']] = target
    log(f'{total} anlık görüntü -> {len(winners)} oturum; {len(alias)} eski kimlik eşlemesi')

    stamp = datetime.now(timezone.utc).isoformat()
    capture_ids = {}
    for row in src.execute('select id,hash from captures order by updated desc'):
        target = alias.get(row['hash'], row['hash'])
        capture_ids.setdefault(target, row['id'])
    turns_cache = {}
    done = 0
    for sha in winners:
        row = src.execute('select hash,agent,session_id,title,cwd,created,messages,archive_path,project,substr(canonical,1,120) head from conversations where hash=?', (sha,)).fetchone()
        turns = json.loads(row['messages'])
        dst.execute('insert into conversations values(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                    (row['hash'], row['agent'], row['session_id'], row['title'], row['cwd'], row['created'], row['messages'],
                     row['archive_path'], row['project'] or '', 1 if '"complete":true' in (row['head'] or '') else 0,
                     len(turns), capture_ids.get(sha, ''), stamp))
        dst.executemany('insert into history_search values(?,?,?,?,?,?,?)',
                        [(sha, i, row['agent'], row['session_id'], row['title'], t.get('text', ''), t.get('role', '')) for i, t in enumerate(turns)])
        dst.execute('insert into history_indexed values(?)', (sha,))
        turns_cache[sha] = [t.get('text', '') for t in turns]
        done += 1
        if done % 200 == 0:
            dst.commit()
            log('  yazılan oturum', done, '/', len(winners))
    dst.executemany('insert into conversation_aliases values(?,?)', alias.items())
    dst.execute("update captures set hash=coalesce((select target from conversation_aliases a where a.hash=captures.hash),hash),duplicate_of=null,proof=''")
    dst.commit()
    log('Konuşmalar ve arama dizini yazıldı')

    # Record evidence: point at the retained snapshot and drop repeated evidence.
    changed = removed = 0
    for row in list(dst.execute('select id,data from notes')):
        note = json.loads(row['data'])
        sources = note.get('sources') or []
        kept, seen = [], set()
        for s in sources:
            conv = s.get('conversation')
            if conv:
                target = alias.get(conv, conv)
                s = {**s, 'conversation': target}
                texts = turns_cache.get(target)
                quote = s.get('quote')
                if texts is not None and quote and isinstance(s.get('turn'), int):
                    if not (0 <= s['turn'] < len(texts) and quote in texts[s['turn']]):
                        found = next((i for i, text in enumerate(texts) if quote in text), None)
                        if found is not None:
                            s['turn'] = found
            key = source_key(s)
            if key in seen:
                removed += 1
                continue
            seen.add(key)
            kept.append(s)
        if kept != sources:
            note['sources'] = kept
            dst.execute('update notes set data=? where id=?', (compact(note), row['id']))
            changed += 1
    dst.execute("""insert into note_search select json_extract(data,'$.id'),json_extract(data,'$.title'),json_extract(data,'$.body'),
                   json_extract(data,'$.project'),coalesce((select group_concat(value,' ') from json_each(data,'$.tags')),'') from notes""")
    dst.commit()
    log(f'Kayıt kanıtları: {changed} kayıt güncellendi, {removed} tekrar eden kaynak çıkarıldı')

    for row in src.execute("select name,sql from sqlite_master where type='index' and sql is not null"):
        table = src.execute('select tbl_name from sqlite_master where name=?', (row['name'],)).fetchone()[0]
        if table in copied:
            dst.execute(row['sql'])
    dst.executescript('''
      CREATE INDEX IF NOT EXISTS conversation_aliases_target ON conversation_aliases(target);
      CREATE INDEX IF NOT EXISTS events_type ON events(type);
    ''')
    dst.commit()
    dst.execute('DETACH DATABASE old')
    check = dst.execute('pragma integrity_check').fetchone()[0]
    assert check == 'ok', check
    counts = {
        'conversations': dst.execute('select count(*) from conversations').fetchone()[0],
        'aliases': dst.execute('select count(*) from conversation_aliases').fetchone()[0],
        'notes': dst.execute('select count(*) from notes').fetchone()[0],
        'history_rows': dst.execute('select count(*) from history_search').fetchone()[0],
    }
    assert counts['notes'] == src.execute('select count(*) from notes').fetchone()[0]
    dst.execute('PRAGMA journal_mode=WAL')
    dst.close()
    src.close()
    legacy = DATA / ('gabios.legacy-' + time.strftime('%Y%m%d') + '.sqlite')
    for suffix in ('-wal', '-shm'):
        Path(str(old_path) + suffix).unlink(missing_ok=True)
    old_path.rename(legacy)
    new_path.rename(old_path)
    log('Takas tamam. Eski dosya:', legacy.name, counts)
    return {'snapshots_before': total, **counts, 'legacy_file': legacy.name}


def reset_derived():
    removed = []
    for name in ('calendar.sqlite', 'unified-search.sqlite'):
        for suffix in ('', '-wal', '-shm'):
            p = DATA / (name + suffix)
            if p.exists():
                p.unlink()
                removed.append(p.name)
    log('Türetilmiş dizinler silindi:', removed)
    return removed


def compact_catalog():
    from backend.file_catalog import generated
    path = DATA / 'file-catalog.sqlite'
    if not path.exists():
        return None
    db = sqlite3.connect(path, timeout=60)
    db.execute('pragma wal_checkpoint(TRUNCATE)')
    excluded = db.execute("select count(*) from files where status='excluded_technical'").fetchone()[0]
    db.execute("delete from chunks where path in (select path from files where status='excluded_technical')")
    db.execute("delete from files where status='excluded_technical'")
    db.commit()
    log('Teknik klasör satırları silindi:', excluded)
    demoted = 0
    rows = db.execute("select path from files where status in ('text_indexed','partial_text')").fetchall()
    for (path,) in rows:
        reason = generated(Path(path))
        if reason:
            db.execute('delete from chunks where path=?', (path,))
            db.execute("update files set status='generated_metadata',detail=?,version='' where path=?", (reason, path))
            demoted += 1
    db.commit()
    log('Üretilmiş/büyük metin içeriği indeksten çıkarıldı:', demoted)
    log('VACUUM (dosya kataloğu)')
    db.execute('VACUUM')
    check = db.execute('pragma quick_check').fetchone()[0]
    db.close()
    assert check == 'ok', check
    return {'technical_rows_removed': excluded, 'generated_text_removed': demoted}


def prune_revisions(keep=40):
    folder = DATA / 'vault-revisions'
    groups = {}
    for f in folder.glob('*.md.gz'):
        groups.setdefault(f.name.rsplit('-', 1)[0], []).append(f)
    removed = 0
    for files in groups.values():
        files.sort(key=lambda f: f.stat().st_mtime, reverse=True)
        for f in files[keep:]:
            f.unlink()
            removed += 1
    log('Eski Markdown sürümleri silindi:', removed)
    return removed


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--finalize', action='store_true', help='Doğrulanmış takastan sonra eski gabios.legacy-*.sqlite dosyasını sil.')
    args = parser.parse_args()
    if DATA == ROOT / 'data' and service_running():
        sys.exit('GabiOS servisi çalışıyor. Önce servisi durdurun.')
    if args.finalize:
        for f in DATA.glob('gabios.legacy-*.sqlite'):
            log('Siliniyor:', f.name, round(f.stat().st_size / 1e9, 2), 'GB')
            f.unlink()
        return
    started = time.monotonic()
    report = {'started': datetime.now(timezone.utc).isoformat()}
    report['conversations'] = compact_conversations()
    report['derived_reset'] = reset_derived()
    report['catalog'] = compact_catalog()
    report['revisions_removed'] = prune_revisions()
    report['elapsed_seconds'] = round(time.monotonic() - started, 1)
    (DATA / 'storage-compaction.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    log('Bitti', report)


if __name__ == '__main__':
    main()

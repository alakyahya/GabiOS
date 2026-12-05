import React, { useEffect, useState } from 'react';
import { Search, MessageSquare, FileText, Users, Archive as ArchiveIcon, Plus, RotateCcw, FolderTree, AlertTriangle } from 'lucide-react';
import { useQuery, invalidate } from '../../lib/store.js';
import { patch } from '../../lib/api.js';
import { Link, navigate, useLocation, setParams } from '../../lib/router.js';
import { FILE_STATUS, AGENT_NOTES } from '../../lib/labels.js';
import { num, relative, bytes, shortDate } from '../../lib/format.js';
import { Tabs, Chip, Agent, Empty, Skeleton, ErrorNotice, Button, useDebounced, Badge, useToast } from '../../ui/index.jsx';
import { openComposer, openPanel } from '../../shell/ui-state.js';

export function Archive({ tab }) {
  return (
    <div className="page">
      <header className="page-head">
        <div className="row"><h1>Arşiv</h1></div>
        <p>Ajanlarla yaptığın bütün konuşmalar, çalışma klasörlerindeki dosyalar ve kişiler. Özgün kaynaklar hiçbir zaman değiştirilmez.</p>
      </header>
      <Tabs value={tab} label="Arşiv bölümleri" onChange={(v) => navigate({ conversations: '/arsiv', files: '/arsiv/dosyalar', people: '/arsiv/kisiler', archived: '/arsiv/arsivlenenler' }[v])} items={[
        { value: 'conversations', label: 'Konuşmalar' }, { value: 'files', label: 'Dosyalar' }, { value: 'people', label: 'Kişiler' }, { value: 'archived', label: 'Arşivlenenler' },
      ]} />
      {tab === 'conversations' && <Conversations />}
      {tab === 'files' && <Files />}
      {tab === 'people' && <People />}
      {tab === 'archived' && <Archived />}
    </div>
  );
}

function Conversations() {
  const location = useLocation();
  const agent = location.search.get('ajan') || '';
  const project = location.search.get('proje') || '';
  const [text, setText] = useState(location.search.get('q') || '');
  const query = useDebounced(text, 250);
  const [limit, setLimit] = useState(40);
  useEffect(() => { setLimit(40); }, [agent, project, query]);
  const { data, loading, error, reload } = useQuery(`conversation-list?${agent}|${project}|${query}|${limit}`, '/api/conversation-list', { query: { agent, project, query, limit } });
  let lastDay = null;
  return (
    <div style={{ display: 'grid', gap: 16 }}>
      <div className="toolbar">
        <div className="search-input" style={{ flex: '1 1 260px', maxWidth: 420 }}>
          <Search aria-hidden="true" />
          <input className="input" id="conv-search" placeholder="Başlık, proje veya klasör ara" value={text} onChange={(e) => setText(e.target.value)} />
        </div>
        {project && <Chip pressed onClick={() => setParams({ proje: null })}>Proje: {project} ✕</Chip>}
      </div>
      <div className="chips">
        <Chip pressed={!agent} onClick={() => setParams({ ajan: null })} count={data?.agents?.reduce((s, a) => s + a.count, 0)}>Tüm ajanlar</Chip>
        {(data?.agents || []).map((a) => (
          <Chip key={a.agent} pressed={agent === a.agent} count={a.count} onClick={() => setParams({ ajan: agent === a.agent ? null : a.agent })} title={AGENT_NOTES[a.agent]}>
            <Agent name={a.agent} />
          </Chip>
        ))}
      </div>
      <p className="muted" style={{ fontSize: 12 }}>Mesajların tam metninde aramak için <kbd className="kbd">Ctrl K</kbd> kullan.</p>
      <ErrorNotice error={error} onRetry={reload} />
      {loading ? <Skeleton rows={8} /> : !data?.items?.length ? <Empty center icon={MessageSquare} title="Konuşma bulunamadı" /> : (
        <div className="panel list conv-list">
          {data.items.map((c) => {
            const day = shortDate(c.last_at);
            const header = day !== lastDay ? <div className="list-day label" key={`d-${c.hash}`}>{day || 'Tarihsiz'}</div> : null;
            lastDay = day;
            return (
              <React.Fragment key={c.hash}>
                {header}
                <Link to={`/arsiv/konusma/${c.hash}`} className="item conv-row" style={{ gridTemplateColumns: 'minmax(0,1fr) auto' }}>
                  <span className="item-main">
                    <span className="item-title">{c.display_title}</span>
                    <span className="item-sub"><Agent name={c.agent} />{c.project ? ` · ${c.project}` : ''} · {num(c.turn_count || 0)} mesaj{c.complete ? '' : ' · kısmi kaynak'}</span>
                  </span>
                  <span className="item-meta">{relative(c.last_at)}</span>
                </Link>
              </React.Fragment>
            );
          })}
        </div>
      )}
      {data && data.total > data.items.length && <div><Button onClick={() => setLimit((l) => l + 60)}>{num(data.total - data.items.length)} konuşma daha</Button></div>}
    </div>
  );
}

function Files() {
  const [text, setText] = useState('');
  const [status, setStatus] = useState('');
  const query = useDebounced(text, 300);
  const [offset, setOffset] = useState(0);
  useEffect(() => { setOffset(0); }, [query, status]);
  const { data, loading, error, reload } = useQuery(`file-catalog?${query}|${status}|${offset}`, '/api/file-catalog', { query: { query, status, offset, limit: 50 } });
  const counts = data?.counts || {};
  const state = data?.state || {};
  return (
    <div style={{ display: 'grid', gap: 16 }}>
      <div className="catalog-summary panel panel-pad">
        <div><span className="label">Katalog</span><strong className="tnum">{num(state.scoped_files || 0)}</strong><span className="muted">dosya</span></div>
        <div><span className="label">Metni okunan</span><strong className="tnum">{num((counts.text_indexed || 0) + (counts.partial_text || 0))}</strong><span className="muted">dosya</span></div>
        <div><span className="label">Atlanan teknik klasör</span><strong className="tnum">{num(state.excluded_technical || 0)}</strong><span className="muted">node_modules, .venv, .git…</span></div>
        <div><span className="label">Son tarama</span><strong>{state.finished ? relative(state.finished) : state.running ? 'sürüyor' : '—'}</strong><span className="muted">30 dakikada bir</span></div>
      </div>
      <div className="toolbar">
        <div className="search-input" style={{ flex: '1 1 260px', maxWidth: 420 }}>
          <Search aria-hidden="true" />
          <input className="input" id="file-search" placeholder="Dosya yolu veya adı" value={text} onChange={(e) => setText(e.target.value)} />
        </div>
        <select className="select" style={{ width: 220 }} aria-label="İşleme durumu" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">Bütün durumlar</option>
          {Object.entries(counts).filter(([k]) => FILE_STATUS[k]).map(([k, n]) => <option key={k} value={k}>{FILE_STATUS[k]} ({num(n)})</option>)}
        </select>
      </div>
      <ErrorNotice error={error} onRetry={reload} />
      {loading ? <Skeleton rows={8} /> : !data?.items?.length ? <Empty center icon={FolderTree} title="Dosya bulunamadı" /> : (
        <div className="panel list">
          {data.items.map((f) => {
            const readable = f.status === 'text_indexed' || f.status === 'partial_text';
            const name = f.path.split('\\').pop();
            const folder = f.path.slice(0, f.path.length - name.length).replace(f.root, '').replace(/^\\/, '');
            return (
              <button key={f.path} type="button" className="item" style={{ gridTemplateColumns: '28px minmax(0,1fr) auto' }} disabled={!readable} onClick={() => readable && openPanel('file', f.path)} title={f.detail}>
                <span className="item-lead">{f.status === 'error' ? <AlertTriangle /> : <FileText />}</span>
                <span className="item-main"><span className="item-title">{name}</span><span className="item-sub">{folder || f.root}</span></span>
                <span className="item-meta"><Badge tone={readable ? '' : 'outline'}>{FILE_STATUS[f.status] || f.status}</Badge><span className="tnum">{bytes(f.size)}</span></span>
              </button>
            );
          })}
        </div>
      )}
      {data && data.total > 50 && (
        <div className="pager">
          <Button size="sm" disabled={offset === 0} onClick={() => setOffset((o) => Math.max(0, o - 50))}>Önceki</Button>
          <span className="count">{num(offset + 1)}–{num(Math.min(offset + 50, data.total))} / {num(data.total)}</span>
          <Button size="sm" disabled={offset + 50 >= data.total} onClick={() => setOffset((o) => o + 50)}>Sonraki</Button>
        </div>
      )}
      {data?.issues?.length > 0 && <p className="muted" style={{ fontSize: 12 }}>{data.issues.length} klasör veya dosya okunamadı; ayrıntılar Sistem › Kaynaklar'da.</p>}
    </div>
  );
}

function People() {
  const { data, loading } = useQuery('v2/people', '/api/v2/people');
  const items = data?.items || [];
  return (
    <div style={{ display: 'grid', gap: 16 }}>
      <div className="toolbar"><span className="muted" style={{ fontSize: 13 }}>Kişiler yalnızca senin eklediğin kayıtlardır; konuşmalardan otomatik kişi üretilmez.</span>
        <Button variant="primary" icon={Plus} onClick={() => openComposer('person')} style={{ marginLeft: 'auto' }}>Kişi ekle</Button></div>
      {loading ? <Skeleton rows={4} /> : !items.length ? <Empty center icon={Users} title="Henüz kişi yok">Birlikte çalıştığın insanları ekle; ajanlar projelerde onları adlarıyla tanır.</Empty> : (
        <div className="people-grid">
          {items.map((p) => (
            <button key={p.id} type="button" className="person-card" onClick={() => openPanel('person', p.id)}>
              <span className="avatar" aria-hidden="true">{p.title.slice(0, 1).toLocaleUpperCase('tr-TR')}</span>
              <span className="item-main"><span className="item-title">{p.title}</span><span className="item-sub">{p.relationship || 'İlişki belirtilmedi'}</span></span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function Archived() {
  const toast = useToast();
  const { data: work, loading } = useQuery('v2/archive', '/api/v2/archive');
  const { data: memory } = useQuery('v3/records?lifecycle=archived', '/api/v3/records', { query: { lifecycle: 'archived', limit: 200 } });
  const collection = { task: 'tasks', project: 'projects', person: 'people', journal: 'journal', view: 'views' };
  const label = { task: 'İş', project: 'Proje', person: 'Kişi', journal: 'Günlük', view: 'Görünüm' };
  async function restoreEntity(item) {
    try {
      await patch(`/api/v2/${collection[item.entity_type]}/${item.id}`, { archived: false, expectedRevision: item.revision });
      invalidate('');
      toast('Geri alındı');
    } catch (e) { toast(e.message, { tone: 'error' }); }
  }
  async function restoreRecord(item) {
    try {
      await patch(`/api/notes/${encodeURIComponent(item.id)}`, { archived: false, expectedRevision: item.revision });
      invalidate('');
      toast('Kayıt arşivden çıkarıldı');
    } catch (e) { toast(e.message, { tone: 'error' }); }
  }
  const all = [
    ...(work?.items || []).map((i) => ({ ...i, kindLabel: label[i.entity_type], restore: () => restoreEntity(i), open: () => (i.entity_type === 'task' ? openPanel('task', i.id) : i.entity_type === 'person' ? openPanel('person', i.id) : i.entity_type === 'project' ? navigate(`/projeler/${i.id}`) : null) })),
    ...(memory?.items || []).map((i) => ({ ...i, kindLabel: 'Hafıza kaydı', restore: () => restoreRecord(i), open: () => openPanel('record', i.id) })),
  ].sort((a, b) => (b.updatedAt || '').localeCompare(a.updatedAt || ''));
  if (loading) return <Skeleton rows={5} />;
  if (!all.length) return <Empty center icon={ArchiveIcon} title="Arşiv boş">Arşivlediğin iş, proje, kişi ve kayıtlar burada durur; istediğin zaman geri alabilirsin.</Empty>;
  return (
    <div className="panel list">
      {all.map((item) => (
        <div key={item.id} className="item" style={{ gridTemplateColumns: 'minmax(0,1fr) auto' }}>
          <button type="button" className="item-main" style={{ textAlign: 'left' }} onClick={item.open}>
            <span className="item-title">{item.title}</span>
            <span className="item-sub">{item.kindLabel} · {item.project} · {relative(item.updatedAt)}</span>
          </button>
          <Button size="sm" icon={RotateCcw} onClick={item.restore}>Geri al</Button>
        </div>
      ))}
    </div>
  );
}

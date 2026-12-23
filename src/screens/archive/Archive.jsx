import React, { useEffect, useState } from 'react';
import { Search, MessageSquare, Users, Archive as ArchiveIcon, Plus, RotateCcw, FolderTree } from 'lucide-react';
import { useQuery } from '../../lib/store.js';
import { at, conversationFilters, ARCHIVED_RECORDS } from '../../lib/data.js';
import { patch } from '../../lib/api.js';
import { navigate, useLocation, setParams } from '../../lib/router.js';
import { FILE_STATUS, AGENT_NOTES, NO_PROJECT } from '../../lib/labels.js';
import { num, relative, bytes } from '../../lib/format.js';
import { Tabs, Chip, Agent, Empty, Skeleton, ErrorNotice, Button, useDebounced, Badge, useToast, Facts } from '../../ui/index.jsx';
import { ConversationList, Yours } from '../../ui/conversations.jsx';
import { openComposer, openPanel, opens } from '../../shell/ui-state.js';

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
  const { agent, project, yours } = conversationFilters(location.search);
  const [text, setText] = useState(location.search.get('q') || '');
  const typed = useDebounced(text, 250);
  const [limit, setLimit] = useState(40);
  useEffect(() => { setLimit(40); }, [agent, project, yours, typed]);
  const query = { agent, project, yours, query: typed, limit };
  const { data, loading, error, reload } = useQuery(at.conversations(query));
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
        <span className="chip-sep" aria-hidden="true" />
        <Yours pressed={yours} count={data?.yours} onChange={(on) => setParams({ benim: on ? 1 : null })} />
      </div>
      <p className="muted with-keyboard">Mesajların tam metninde aramak için <kbd className="kbd">Ctrl K</kbd> kullan.</p>
      <ErrorNotice error={error} onRetry={reload} />
      {loading ? <Skeleton rows={8} /> : !data?.items?.length ? <Empty center icon={MessageSquare} title="Konuşma bulunamadı" /> : (
        <ConversationList items={data.items} query={query} />
      )}
      {data && data.total > data.items.length && <div><Button onClick={() => setLimit((l) => l * 2 + 20)}>{num(data.total - data.items.length)} konuşma daha</Button></div>}
    </div>
  );
}

function Files() {
  const [text, setText] = useState('');
  const [status, setStatus] = useState('');
  const query = useDebounced(text, 300);
  const [offset, setOffset] = useState(0);
  useEffect(() => { setOffset(0); }, [query, status]);
  const { data, loading, error, reload } = useQuery(at.files({ query, status, offset }));
  const counts = data?.counts || {};
  const state = data?.state || {};
  return (
    <div style={{ display: 'grid', gap: 16 }}>
      <Facts items={[
        ['Katalogdaki dosya', num(state.scoped_files || 0)],
        ['Metni okunan dosya', num((counts.text_indexed || 0) + (counts.partial_text || 0))],
        ['Atlanan teknik klasör', num(state.excluded_technical || 0), 'node_modules, .venv, .git ve benzerleri'],
        ['Son tarama', state.finished ? relative(state.finished) : state.running ? 'sürüyor' : '—', '5 dakikada bir'],
      ]} />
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
      {loading ? <Skeleton rows={8} /> : !data?.items?.length ? <Empty center icon={FolderTree} title="Dosya bulunamadı">Burada yalnızca adlarda ve yollarda aranır. Dosyaların içinde aramak için <kbd className="kbd">Ctrl K</kbd> kullan.</Empty> : (
        <div className="panel list">
          {data.items.map((f) => {
            const readable = f.status === 'text_indexed' || f.status === 'partial_text';
            const name = f.path.split('\\').pop();
            const folder = f.path.slice(0, f.path.length - name.length).replace(f.root, '').replace(/^\\/, '');
            return (
              <button key={f.path} type="button" className="item" style={{ gridTemplateColumns: 'minmax(0,1fr) auto' }} disabled={!readable} {...opens('file', f.path)} title={f.detail}>
                <span className="item-main"><span className="item-title">{name}</span><span className="item-sub">{folder || f.root}</span></span>
                <span className="item-meta">{!readable && <Badge tone={f.status === 'error' ? 'risk' : ''}>{FILE_STATUS[f.status] || f.status}</Badge>}<span className="tnum">{bytes(f.size)}</span></span>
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
      {data?.issues?.length > 0 && <p className="muted">{data.issues.length} klasör veya dosya okunamadı; ayrıntılar Sistem › Kaynaklar'da.</p>}
    </div>
  );
}

function People() {
  const { data, loading } = useQuery(at.people);
  const items = data?.items || [];
  return (
    <div style={{ display: 'grid', gap: 16 }}>
      <div className="toolbar"><span className="muted">Kişiler yalnızca senin eklediğin kayıtlardır; konuşmalardan otomatik kişi üretilmez.</span>
        <Button variant="primary" icon={Plus} onClick={() => openComposer('person')} style={{ marginLeft: 'auto' }}>Kişi ekle</Button></div>
      {loading ? <Skeleton rows={4} /> : !items.length ? <Empty center icon={Users} title="Henüz kişi yok">Birlikte çalıştığın insanları ekle; ajanlar projelerde onları adlarıyla tanır.</Empty> : (
        <div className="list">
          {items.map((p) => (
            <button key={p.id} type="button" className="item" style={{ gridTemplateColumns: 'minmax(0,1fr)' }} {...opens('person', p.id)}>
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
  const { data: work, loading } = useQuery(at.archived);
  const { data: memory } = useQuery(ARCHIVED_RECORDS);
  const collection = { task: 'tasks', project: 'projects', person: 'people', journal: 'journal', view: 'views' };
  const label = { task: 'İş', project: 'Proje', person: 'Kişi', journal: 'Günlük', view: 'Görünüm' };
  async function restoreEntity(item) {
    try {
      await patch(`/api/v2/${collection[item.entity_type]}/${item.id}`, { archived: false, expectedRevision: item.revision });
      toast(item.dismissed ? `“${item.title}” artık bir proje` : 'Geri alındı');
    } catch (e) { toast(e.message, { tone: 'error' }); }
  }
  async function restoreRecord(item) {
    try {
      await patch(`/api/notes/${encodeURIComponent(item.id)}`, { archived: false, expectedRevision: item.revision });
      toast('Kayıt arşivden çıkarıldı');
    } catch (e) { toast(e.message, { tone: 'error' }); }
  }
  const all = [
    ...(work?.items || []).map((i) => ({ ...i, kindLabel: label[i.entity_type], restore: () => restoreEntity(i), open: () => (i.entity_type === 'task' ? openPanel('task', i.id) : i.entity_type === 'person' ? openPanel('person', i.id) : i.entity_type === 'project' ? navigate(`/projeler/${i.id}`) : null) })),
    ...(memory?.items || []).map((i) => ({ ...i, kindLabel: 'Hafıza kaydı', restore: () => restoreRecord(i), open: () => openPanel('record', i.id) })),
  ].sort((a, b) => (b.updatedAt || '').localeCompare(a.updatedAt || ''));
  const [away, put] = [true, false].map((which) => all.filter((item) => Boolean(item.dismissed) === which));
  const rows = (items) => (
    <div className="panel list">
      {items.map((item) => (
        <div key={item.id} className="item" style={{ gridTemplateColumns: 'minmax(0,1fr) auto' }}>
          <button type="button" className="item-main" style={{ textAlign: 'left' }} onClick={item.open}>
            <span className="item-title">{item.title}</span>
            <span className="item-sub">{item.dismissed ? NO_PROJECT[item.dismissed] : `${item.kindLabel} · ${item.project} · ${relative(item.updatedAt)}`}</span>
          </button>
          <Button size="sm" icon={RotateCcw} onClick={item.restore}>{item.dismissed ? 'Proje say' : 'Geri al'}</Button>
        </div>
      ))}
    </div>
  );
  if (loading) return <Skeleton rows={5} />;
  return (
    <div style={{ display: 'grid', gap: 40 }}>
      {put.length ? rows(put) : <Empty center icon={ArchiveIcon} title="Arşiv boş">Arşivlediğin iş, proje, kişi ve kayıtlar burada durur; istediğin zaman geri alabilirsin.</Empty>}
      {away.length > 0 && (
        <details className="put-away">
          <summary>Proje sayılmayanlar ({num(away.length)})</summary>
          <p className="muted">Adları yalnız klasörlerde geçen, başka bir projeyle birleşen ya da listeden çıkarılan kartlar. Biri gerçekten projeyse geri getir.</p>
          {rows(away)}
        </details>
      )}
    </div>
  );
}

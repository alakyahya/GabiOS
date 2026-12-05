import React, { useEffect, useState } from 'react';
import { Search, List, Table2, Pin, Wand2, FileText } from 'lucide-react';
import { useQuery } from '../../lib/store.js';
import { useLocation, setParams } from '../../lib/router.js';
import { kindLabel, LIFECYCLE } from '../../lib/labels.js';
import { num, relative, shortId } from '../../lib/format.js';
import { Chip, Segmented, StatusBadge, Badge, Agent, Empty, Skeleton, ErrorNotice, Button, useDebounced } from '../../ui/index.jsx';
import { openPanel } from '../../shell/ui-state.js';

const STATUS_CHIPS = [['', 'Tümü'], ['Geçerli', 'Geçerli'], ['İncelemede', 'İncelemede'], ['Taslak', 'Taslak']];

export function Records() {
  const location = useLocation();
  const p = location.search;
  const filters = {
    q: p.get('q') || '', status: p.get('durum') || '', kind: p.get('tur') || '', project: p.get('proje') || '',
    lifecycle: p.get('yasam') || 'current', pinned: p.get('sabit') === '1', sort: p.get('sirala') || 'updated',
  };
  const view = p.get('gorunum') || 'list';
  const [text, setText] = useState(filters.q);
  const q = useDebounced(text, 250);
  useEffect(() => { if (q !== filters.q) setParams({ q }); }, [q]); // eslint-disable-line
  const [limit, setLimit] = useState(60);
  const key = `v3/records?${new URLSearchParams({ ...filters, pinned: filters.pinned ? '1' : '', limit })}`;
  const { data, loading, error, reload, refreshing } = useQuery(key, '/api/v3/records', { query: { ...filters, limit } });
  const facets = data?.facets || {};
  const panel = p.get('panel');
  const kinds = Object.entries(facets.kind || {}).reduce((acc, [k, n]) => { const label = kindLabel(k); acc[label] = acc[label] || { n: 0, raw: k }; acc[label].n += n; return acc; }, {});
  return (
    <div style={{ display: 'grid', gap: 16 }}>
      <div className="toolbar">
        <div className="search-input" style={{ flex: '1 1 260px', maxWidth: 420 }}>
          <Search aria-hidden="true" />
          <input className="input" id="records-search" placeholder="Kayıtlarda ara" value={text} onChange={(e) => setText(e.target.value)} />
        </div>
        <select className="select" style={{ width: 190 }} aria-label="Proje" value={filters.project} onChange={(e) => setParams({ proje: e.target.value })}>
          <option value="">Bütün projeler</option>
          {Object.entries(facets.project || {}).sort((a, b) => b[1] - a[1]).map(([name, n]) => <option key={name} value={name}>{name} ({n})</option>)}
        </select>
        <select className="select" style={{ width: 170 }} aria-label="Yaşam döngüsü" value={filters.lifecycle} onChange={(e) => setParams({ yasam: e.target.value === 'current' ? null : e.target.value })}>
          {Object.entries(LIFECYCLE).map(([k, v]) => <option key={k} value={k}>{v}{facets.lifecycle?.[k] !== undefined ? ` (${facets.lifecycle[k]})` : ''}</option>)}
        </select>
        <Segmented label="Görünüm" value={view} onChange={(v) => setParams({ gorunum: v === 'list' ? null : v })} items={[{ value: 'list', label: 'Liste', icon: List }, { value: 'table', label: 'Tablo', icon: Table2 }]} />
      </div>
      <div className="chips">
        {STATUS_CHIPS.map(([value, label]) => <Chip key={label} pressed={filters.status === value} count={value ? facets.status?.[value] || 0 : undefined} onClick={() => setParams({ durum: value })}>{label}</Chip>)}
        <span className="chip-sep" aria-hidden="true" />
        {Object.entries(kinds).map(([label, { n, raw }]) => <Chip key={label} pressed={filters.kind === raw} count={n} onClick={() => setParams({ tur: filters.kind === raw ? '' : raw })}>{label}</Chip>)}
        <Chip pressed={filters.pinned} onClick={() => setParams({ sabit: filters.pinned ? null : '1' })}><Pin size={12} /> Sabitlenen</Chip>
      </div>
      <ErrorNotice error={error} onRetry={reload} />
      <div className="result-line"><span className="count">{loading ? 'Yükleniyor…' : `${num(data?.total || 0)} kayıt`}</span>{refreshing && !loading && <span className="spinner" />}
        <select className="select" style={{ width: 160, height: 28, fontSize: 12, marginLeft: 'auto' }} aria-label="Sıralama" value={filters.sort} onChange={(e) => setParams({ sirala: e.target.value === 'updated' ? null : e.target.value })}>
          <option value="updated">Son güncellenen</option><option value="created">Son eklenen</option><option value="title">Başlığa göre</option>
        </select>
      </div>
      {loading ? <Skeleton rows={8} /> : !data?.items?.length ? (
        <Empty center icon={FileText} title="Bu filtrelerle kayıt yok">Filtreleri gevşetmeyi ya da farklı bir kelime aramayı dene.</Empty>
      ) : view === 'table' ? (
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th>Başlık</th><th>Tür</th><th>Durum</th><th>Proje</th><th>Kaynak</th><th className="num">Kanıt</th><th>Güncellendi</th></tr></thead>
            <tbody>
              {data.items.map((r) => (
                <tr key={r.id} onClick={() => openPanel('record', r.id)} aria-selected={panel === `record:${r.id}`}>
                  <td style={{ maxWidth: 380 }}><div className="item-title">{r.pinned && <Pin size={11} />} {r.title}</div></td>
                  <td>{kindLabel(r.kind)}</td><td><StatusBadge status={r.status} /></td><td>{r.project}</td>
                  <td><Agent name={r.agent} /></td><td className="num">{r.sources_total}</td><td className="muted">{relative(r.updatedAt)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="panel list record-list">
          {data.items.map((r) => (
            <button key={r.id} type="button" className="item record-row" aria-selected={panel === `record:${r.id}`} onClick={() => openPanel('record', r.id)}>
              <span className="item-main">
                <span className="record-row-top">
                  <span className="item-title">{r.pinned && <Pin size={12} className="pin-icon" />}{r.title}</span>
                </span>
                <span className="item-sub clamp-2">{r.excerpt}</span>
                <span className="record-row-meta">
                  <StatusBadge status={r.status} />
                  <Badge tone="outline">{kindLabel(r.kind)}</Badge>
                  {r.reviewed_by === 'auto_triage' && <Badge tone="stamp"><Wand2 size={10} /> Otomatik</Badge>}
                  <span>{r.project}</span>
                  {r.agent && <Agent name={r.agent} />}
                  {r.sources_total > 0 && <span>{r.sources_total} kanıt</span>}
                  <span className="rid">{shortId(r.id)}</span>
                </span>
              </span>
              <span className="item-meta">{relative(r.updatedAt)}</span>
            </button>
          ))}
        </div>
      )}
      {data && data.total > data.items.length && <div><Button onClick={() => setLimit((l) => Math.min(200, l + 60))} disabled={limit >= 200}>{limit >= 200 ? 'Daha fazlası için aramayı daralt' : `${num(data.total - data.items.length)} kayıt daha yükle`}</Button></div>}
    </div>
  );
}

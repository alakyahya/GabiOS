import React, { useState } from 'react';
import { Check, Pencil, Pin, PinOff, Archive, Undo2, Link2, History, Quote, ExternalLink, Trash2, Wand2, Plus, RotateCcw } from 'lucide-react';
import { patch, post, del } from '../../lib/api.js';
import { useQuery, invalidate } from '../../lib/store.js';
import { Link, setParams } from '../../lib/router.js';
import { kindLabel, KIND_OPTIONS, RELATION_TYPES, LIFECYCLE, VALIDITY } from '../../lib/labels.js';
import { fullDate, relative, shortId, num } from '../../lib/format.js';
import {
  Button, StatusBadge, KindBadge, Agent, Badge, Prose, Skeleton, ErrorNotice, Tabs, Field, Notice, Empty, When, useToast, useDebounced, ConfirmButton,
} from '../../ui/index.jsx';

export function RecordPanel({ id }) {
  const { data: record, error, loading, reload } = useQuery(`v3/records/${id}`, `/api/v3/records/${encodeURIComponent(id)}`);
  const [tab, setTab] = useState('content');
  const [editing, setEditing] = useState(false);
  if (loading) return <Skeleton rows={5} />;
  if (error) return <ErrorNotice error={error} onRetry={reload} />;
  if (!record) return null;
  return (
    <div style={{ display: 'grid', gap: 18 }}>
      <RecordHeader record={record} />
      {editing ? <RecordEditor record={record} onDone={() => setEditing(false)} /> : (
        <>
          <RecordActions record={record} onEdit={() => setEditing(true)} />
          <Tabs value={tab} onChange={setTab} label="Kayıt bölümleri" items={[
            { value: 'content', label: 'İçerik' },
            { value: 'evidence', label: 'Kanıt', count: record.sources_total },
            { value: 'links', label: 'Bağlantılar', count: record.linked?.length || 0 },
            { value: 'versions', label: 'Sürümler', count: record.revisions_total },
          ]} />
          {tab === 'content' && <RecordContent record={record} />}
          {tab === 'evidence' && <Evidence record={record} />}
          {tab === 'links' && <Links record={record} />}
          {tab === 'versions' && <Versions record={record} />}
        </>
      )}
    </div>
  );
}

function RecordHeader({ record }) {
  return (
    <div style={{ display: 'grid', gap: 10 }}>
      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
        <KindBadge kind={record.kind} />
        <StatusBadge status={record.status} />
        {record.lifecycle !== 'current' && <Badge tone="outline">{LIFECYCLE[record.lifecycle]}</Badge>}
        {record.validity && record.validity !== 'current' && <Badge tone="warn">{VALIDITY[record.validity]}</Badge>}
        {record.reviewed_by === 'auto_triage' && <Badge tone="stamp"><Wand2 size={11} /> Otomatik onay</Badge>}
        {record.pinned && <Badge tone="stamp"><Pin size={11} /> Sabit</Badge>}
      </div>
      <h2 style={{ fontSize: 'var(--t-xl)', fontWeight: 700, letterSpacing: '-.02em' }}>{record.title}</h2>
      <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'center', fontSize: 'var(--t-xs)' }} className="muted">
        <span>{record.project}</span>
        <span className="rid" title={record.id}>{shortId(record.id)} · rev. {record.revision}</span>
        <When value={record.updatedAt} prefix="Güncellendi " />
      </div>
    </div>
  );
}

function useRecordMutation(record) {
  const toast = useToast();
  return async (patchBody, message) => {
    try {
      await patch(`/api/notes/${encodeURIComponent(record.id)}`, { ...patchBody, expectedRevision: record.revision });
      invalidate('');
      if (message) toast(message);
    } catch (error) {
      toast(error.message, { tone: 'error' });
    }
  };
}

function RecordActions({ record, onEdit }) {
  const mutate = useRecordMutation(record);
  const toast = useToast();
  const triage = record.triage;
  async function undoTriage() {
    try {
      await post(`/api/v3/records/${encodeURIComponent(record.id)}/triage-undo`, { expectedRevision: record.revision });
      invalidate('');
      toast('Gelen kutusuna geri alındı');
    } catch (error) { toast(error.message, { tone: 'error' }); }
  }
  return (
    <div style={{ display: 'grid', gap: 12 }}>
      {triage && !triage.undone_at && (
        <Notice tone="info" icon={Wand2}>
          <strong>{triage.verdict === 'approve' ? 'GabiOS bunu kendisi onayladı.' : triage.verdict === 'dismiss' ? 'GabiOS bunu hafızaya almadı.' : triage.verdict === 'merged' ? 'Tekrar eden bir kayıttı; birleştirildi.' : 'GabiOS bunu senin kararına bıraktı.'}</strong>{' '}
          {triage.reason}{' '}
          {triage.verdict !== 'review' && <button type="button" className="btn btn-sm btn-quiet" onClick={undoTriage} style={{ marginLeft: 4 }}><Undo2 size={13} /> Geri al</button>}
        </Notice>
      )}
      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
        {record.status !== 'Geçerli' && <Button variant="primary" size="sm" icon={Check} onClick={() => mutate({ status: 'Geçerli' }, 'Onaylandı; ajanlar artık bu kaydı bağlam olarak alır')}>Onayla</Button>}
        {record.status === 'Geçerli' && <Button size="sm" icon={Undo2} onClick={() => mutate({ status: 'İncelemede' }, 'İncelemeye alındı')}>Onayı kaldır</Button>}
        <Button size="sm" icon={Pencil} onClick={onEdit}>Düzenle</Button>
        <Button size="sm" icon={record.pinned ? PinOff : Pin} onClick={() => mutate({ pinned: !record.pinned }, record.pinned ? 'Sabitleme kaldırıldı' : 'Sabitlendi')}>{record.pinned ? 'Sabitlemeyi kaldır' : 'Sabitle'}</Button>
        {record.lifecycle === 'archived'
          ? <Button size="sm" icon={RotateCcw} onClick={() => mutate({ archived: false }, 'Arşivden çıkarıldı')}>Arşivden çıkar</Button>
          : <ConfirmButton size="sm" icon={Archive} confirmLabel="Arşivle?" onConfirm={() => mutate({ archived: true }, 'Arşivlendi')}>Arşivle</ConfirmButton>}
      </div>
    </div>
  );
}

function RecordContent({ record }) {
  return (
    <div style={{ display: 'grid', gap: 18 }}>
      <Prose text={record.body} />
      <dl className="meta-grid">
        <dt>Kaynak</dt><dd>{record.source || '—'}</dd>
        {record.why && <><dt>Neden önemli</dt><dd>{record.why}</dd></>}
        {record.tags?.length > 0 && <><dt>Etiketler</dt><dd>{record.tags.join(', ')}</dd></>}
        <dt>Oluşturuldu</dt><dd>{fullDate(record.createdAt || record.date) || '—'}</dd>
        {(record.valid_from || record.valid_until) && <><dt>Geçerlilik</dt><dd>{record.valid_from ? fullDate(record.valid_from) : 'Başlangıçsız'} → {record.valid_until ? fullDate(record.valid_until) : 'süresiz'}</dd></>}
        {record.superseded_by && <><dt>Yerine geçen</dt><dd><button type="button" className="link" onClick={() => openRecord(record.superseded_by)}>{shortId(record.superseded_by)}</button></dd></>}
      </dl>
      {record.history?.length > 0 && (
        <div style={{ display: 'grid', gap: 8 }}>
          <span className="label">Geçmiş</span>
          <ol className="timeline">
            {record.history.slice(0, 8).map((h, i) => <li key={i}><span>{h.text}</span><When value={h.time} /></li>)}
          </ol>
        </div>
      )}
    </div>
  );
}

const openRecord = (id) => setParams({ panel: `record:${id}` });

function Evidence({ record }) {
  if (!record.sources?.length) return <Empty icon={Quote} title="Kaynak yok">Bu kayıt GabiOS içinde elle yazıldı; bağlı bir konuşma alıntısı yok.</Empty>;
  return (
    <div style={{ display: 'grid', gap: 14 }}>
      {record.sources.map((s, i) => (
        <figure key={i} data-agent={agentFor(s.agent)} style={{ display: 'grid', gap: 4 }}>
          {s.quote ? <blockquote className="quote">{s.quote}</blockquote> : <div className="quote" style={{ fontFamily: 'var(--font-ui)', fontSize: 13 }}>{s.label || s.path || 'Kaynak'}</div>}
          <figcaption className="quote-meta">
            <Agent name={s.agent} />
            {s.conversation_title && <span>{s.conversation_title.slice(0, 80)}</span>}
            {s.conversation && <Link to={`/arsiv/konusma/${s.conversation}?tur=${s.turn ?? 0}`} className="link"><ExternalLink size={11} /> Konuşmada aç</Link>}
          </figcaption>
        </figure>
      ))}
      {record.sources_total > record.sources.length && <p className="muted" style={{ fontSize: 12 }}>{num(record.sources_total - record.sources.length)} kaynak daha var.</p>}
    </div>
  );
}

const agentFor = (name) => ({ Claude: 'claude', Codex: 'codex', Hermes: 'hermes', Antigravity: 'antigravity', Ollama: 'ollama', Gemini: 'gemini' }[name] || 'other');

function Links({ record }) {
  const toast = useToast();
  const [adding, setAdding] = useState(false);
  const [query, setQuery] = useState('');
  const [type, setType] = useState('related_to');
  const q = useDebounced(query, 250);
  const { data: found } = useQuery(q.length > 1 ? `v3/records?q=${q}&limit=8&link` : null, '/api/v3/records', { query: { q, limit: 8 } });
  async function link(target) {
    try {
      await post('/api/v2/relationships', { fromId: record.id, toId: target.id, type });
      invalidate('');
      setAdding(false);
      setQuery('');
      toast('Bağlantı eklendi');
    } catch (error) { toast(error.message, { tone: 'error' }); }
  }
  async function unlink(rel) {
    try {
      await del(`/api/v2/relationships/${rel.id}`);
      invalidate('');
      toast('Bağlantı kaldırıldı');
    } catch (error) { toast(error.message, { tone: 'error' }); }
  }
  const linked = Object.fromEntries((record.linked || []).map((l) => [l.id, l]));
  return (
    <div style={{ display: 'grid', gap: 12 }}>
      {record.relationships?.length ? (
        <div className="list panel">
          {record.relationships.map((rel) => {
            const other = rel.from_id === record.id ? rel.to_id : rel.from_id;
            const outgoing = rel.from_id === record.id;
            return (
              <div key={rel.id} className="item" style={{ gridTemplateColumns: 'minmax(0,1fr) auto' }}>
                <button type="button" className="item-main" style={{ textAlign: 'left' }} onClick={() => openRecord(other)}>
                  <span className="item-sub">{outgoing ? RELATION_TYPES[rel.type] : `${RELATION_TYPES[rel.type]} (gelen)`}</span>
                  <span className="item-title">{linked[other]?.title || other}</span>
                </button>
                <button type="button" className="icon-btn" aria-label="Bağlantıyı kaldır" title="Bağlantıyı kaldır" onClick={() => unlink(rel)}><Trash2 /></button>
              </div>
            );
          })}
        </div>
      ) : <Empty icon={Link2} title="Bağlantı yok">Bu kaydı destekleyen, çelişen ya da yerine geçen kayıtları bağlayabilirsin.</Empty>}
      {adding ? (
        <div className="panel panel-pad" style={{ display: 'grid', gap: 10 }}>
          <div className="form-grid">
            <Field label="İlişki">
              <select className="select" id="rel-type" value={type} onChange={(e) => setType(e.target.value)}>
                {Object.entries(RELATION_TYPES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
            </Field>
            <Field label="Kayıt ara"><input className="input" id="rel-query" autoFocus value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Başlık veya içerik" /></Field>
          </div>
          <div className="list">
            {(found?.items || []).filter((r) => r.id !== record.id).map((r) => (
              <button key={r.id} type="button" className="item" style={{ gridTemplateColumns: 'minmax(0,1fr) auto' }} onClick={() => link(r)}>
                <span className="item-main"><span className="item-title">{r.title}</span><span className="item-sub">{r.project} · {kindLabel(r.kind)}</span></span>
                <Plus size={15} />
              </button>
            ))}
          </div>
          <div><Button size="sm" variant="quiet" onClick={() => setAdding(false)}>Vazgeç</Button></div>
        </div>
      ) : <div><Button size="sm" icon={Plus} onClick={() => setAdding(true)}>Bağlantı ekle</Button></div>}
    </div>
  );
}

function Versions({ record }) {
  const toast = useToast();
  const { data, loading, error } = useQuery(`v2/memory/${record.id}/revisions@${record.revision}`, `/api/v2/memory/${encodeURIComponent(record.id)}/revisions`);
  const [open, setOpen] = useState(null);
  const { data: diff } = useQuery(open ? `v2/memory/${record.id}/revisions/${open}@${record.revision}` : null, `/api/v2/memory/${encodeURIComponent(record.id)}/revisions/${open}`);
  async function restore(revision) {
    try {
      await post(`/api/v2/memory/${encodeURIComponent(record.id)}/restore`, { revision, expectedRevision: record.revision });
      invalidate('');
      toast(`${revision}. sürüm geri yüklendi (yeni sürüm olarak)`);
      setOpen(null);
    } catch (e) { toast(e.message, { tone: 'error' }); }
  }
  if (loading) return <Skeleton rows={3} />;
  if (error) return <ErrorNotice error={error} />;
  return (
    <div style={{ display: 'grid', gap: 12 }}>
      <div className="list panel">
        {(data?.revisions || []).map((r) => (
          <button key={r.revision} type="button" className="item" aria-selected={open === r.revision} style={{ gridTemplateColumns: '48px minmax(0,1fr) auto' }} onClick={() => setOpen(open === r.revision ? null : r.revision)}>
            <span className="rid">rev. {r.revision}</span>
            <span className="item-main"><span className="item-title">{r.title}</span><span className="item-sub">{r.actor} · {r.status}</span></span>
            <span className="item-meta">{relative(r.at)}</span>
          </button>
        ))}
      </div>
      {open && diff && (
        <div className="panel panel-pad" style={{ display: 'grid', gap: 10 }}>
          <div className="section-head"><span className="label">rev. {open} → rev. {diff.compareTo} farkı</span>
            {open !== record.revision && <Button size="sm" icon={History} onClick={() => restore(open)}>Bu sürüme dön</Button>}
          </div>
          {diff.diff.length === 0 && <p className="muted">Fark yok.</p>}
          {diff.bodyDiff && <pre className="diff">{diff.bodyDiff.split('\n').slice(2).map((line, i) => <span key={i} className={line.startsWith('+') ? 'add' : line.startsWith('-') ? 'del' : ''}>{line}{'\n'}</span>)}</pre>}
          {diff.diff.filter((d) => d.field !== 'body' && !['updatedAt', 'date', 'revision'].includes(d.field)).map((d) => (
            <div key={d.field} className="mono" style={{ overflowWrap: 'anywhere' }}><strong>{d.field}</strong>: {short(d.before)} → {short(d.after)}</div>
          ))}
        </div>
      )}
    </div>
  );
}

const short = (value) => {
  const text = typeof value === 'string' ? value : JSON.stringify(value);
  return text === undefined ? '—' : text.length > 120 ? `${text.slice(0, 120)}…` : text;
};

function RecordEditor({ record, onDone }) {
  const toast = useToast();
  const [form, setForm] = useState({ title: record.title, body: record.body, kind: kindLabel(record.kind), project: record.project, tags: (record.tags || []).join(', ') });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }));
  async function save(event) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await patch(`/api/notes/${encodeURIComponent(record.id)}`, {
        title: form.title, body: form.body, kind: form.kind, project: form.project,
        tags: form.tags.split(',').map((t) => t.trim()).filter(Boolean), expectedRevision: record.revision,
      });
      invalidate('');
      toast('Kaydedildi; Obsidian dosyası da güncellendi');
      onDone();
    } catch (err) { setError(err); } finally { setBusy(false); }
  }
  return (
    <form onSubmit={save} style={{ display: 'grid', gap: 14 }}>
      <Field label="Başlık"><input className="input" id="edit-title" value={form.title} onChange={set('title')} required maxLength={180} /></Field>
      <Field label="İçerik"><textarea className="textarea" id="edit-body" value={form.body} onChange={set('body')} rows={10} /></Field>
      <div className="form-grid">
        <Field label="Tür"><select className="select" id="edit-kind" value={form.kind} onChange={set('kind')}>{[...new Set([...KIND_OPTIONS, form.kind])].map((k) => <option key={k}>{k}</option>)}</select></Field>
        <Field label="Proje"><input className="input" id="edit-project" value={form.project} onChange={set('project')} /></Field>
      </div>
      <Field label="Etiketler"><input className="input" id="edit-tags" value={form.tags} onChange={set('tags')} /></Field>
      <ErrorNotice error={error} />
      <div className="form-actions"><Button variant="quiet" onClick={onDone}>Vazgeç</Button><Button variant="primary" type="submit" busy={busy}>Kaydet</Button></div>
    </form>
  );
}

import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Check, X, ArrowDown, Pencil, Wand2, Undo2, PartyPopper, ExternalLink, Sparkles } from 'lucide-react';
import { useQuery, invalidate, setQueryData } from '../../lib/store.js';
import { patch, post } from '../../lib/api.js';
import { Link } from '../../lib/router.js';
import { kindLabel, KIND_OPTIONS } from '../../lib/labels.js';
import { num, relative } from '../../lib/format.js';
import { Button, Agent, Badge, Empty, Skeleton, ErrorNotice, Kbd, useToast, Segmented, Field } from '../../ui/index.jsx';
import { openPanel } from '../../shell/ui-state.js';

export function Inbox() {
  const toast = useToast();
  const queue = useQuery('v3/records?inbox', '/api/v3/records', { query: { status: 'İncelemede', limit: 200 } });
  const items = useMemo(() => [...(queue.data?.items || [])].sort((a, b) => (b.triage?.score ?? 0) - (a.triage?.score ?? 0)), [queue.data]);
  const [index, setIndex] = useState(0);
  const [kind, setKind] = useState(null);
  const listRef = useRef(null);
  const current = items[Math.min(index, items.length - 1)];
  const detail = useQuery(current ? `v3/records/${current.id}` : null, `/api/v3/records/${encodeURIComponent(current?.id || '')}`, { keepPrevious: false });

  useEffect(() => { setKind(null); }, [current?.id]);
  useEffect(() => {
    listRef.current?.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: 'nearest' });
  }, [index]);

  async function decide(record, verdict) {
    const fresh = detail.data?.id === record.id ? detail.data : record;
    // Remove from the queue right away; the server write follows.
    setQueryData('v3/records?inbox', (data) => data && { ...data, items: data.items.filter((r) => r.id !== record.id), total: data.total - 1 });
    try {
      if (verdict === 'approve') {
        await patch(`/api/notes/${encodeURIComponent(record.id)}`, { status: 'Geçerli', kind: kind || kindLabel(fresh.kind), triage_locked: true, expectedRevision: fresh.revision });
        toast('Onaylandı · ajanlar artık bunu bilecek', { action: { label: 'Geri al', run: () => revert(record.id) } });
      } else {
        await patch(`/api/notes/${encodeURIComponent(record.id)}`, { excluded_curation: true, exclude_reason: 'Kullanıcı kalıcı hafızaya almadı.', triage_locked: true, expectedRevision: fresh.revision });
        toast('Hafızaya alınmadı · kaynak arşivde duruyor', { action: { label: 'Geri al', run: () => revert(record.id) } });
      }
      invalidate('');
    } catch (error) {
      toast(error.message, { tone: 'error' });
      invalidate('');
    }
  }
  async function revert(id) {
    const fresh = await fetch(`/api/v3/records/${encodeURIComponent(id)}`).then((r) => r.json());
    await patch(`/api/notes/${encodeURIComponent(id)}`, { status: 'İncelemede', excluded_curation: false, exclude_reason: '', expectedRevision: fresh.revision });
    invalidate('');
  }

  useEffect(() => {
    const onKey = (event) => {
      if (event.target.closest('input, textarea, select, [contenteditable], dialog') || event.ctrlKey || event.metaKey || event.altKey) return;
      if (!current) return;
      const key = event.key.toLowerCase();
      if (key === 'j' || event.key === 'ArrowDown') { event.preventDefault(); setIndex((i) => Math.min(i + 1, items.length - 1)); }
      else if (key === 'k' || event.key === 'ArrowUp') { event.preventDefault(); setIndex((i) => Math.max(i - 1, 0)); }
      else if (key === 'a') { event.preventDefault(); decide(current, 'approve'); }
      else if (key === 'r') { event.preventDefault(); decide(current, 'reject'); }
      else if (key === 'e') { event.preventDefault(); openPanel('record', current.id); }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });

  return (
    <div style={{ display: 'grid', gap: 28 }}>
      <TriageSummary remaining={queue.data?.total ?? items.length} />
      <ErrorNotice error={queue.error} onRetry={queue.reload} />
      {queue.loading ? <Skeleton rows={6} /> : !items.length ? (
        <Empty center icon={PartyPopper} title="Gelen kutusu boş">Kararını bekleyen kayıt kalmadı. Yeni konuşmalardan çıkan adaylar önce otomatik ayıklanır, yalnızca belirsizler buraya düşer.</Empty>
      ) : (
        <div className="inbox">
          <div className="inbox-list panel" ref={listRef} role="listbox" aria-label="İncelenecek kayıtlar">
            {items.map((item, i) => (
              <button key={item.id} type="button" role="option" aria-selected={item.id === current?.id} className="inbox-item" onClick={() => setIndex(i)}>
                <span className="inbox-item-top">
                  <Badge tone="outline">{kindLabel(item.kind)}</Badge>
                  <Agent name={item.agent} />
                  <span className="muted" style={{ marginLeft: 'auto', fontSize: 11 }}>{item.project}</span>
                </span>
                <span className="inbox-item-title">{item.title}</span>
                {item.triage?.score !== undefined && <span className="likelihood" title="Kalıcı olma olasılığı (ayıklama puanı)"><i style={{ width: `${Math.min(100, item.triage.score)}%` }} /></span>}
              </button>
            ))}
          </div>
          <div className="inbox-detail panel panel-pad">
            {current && (
              <>
                <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
                  <span className="label">{index + 1} / {items.length}</span>
                  <span className="muted" style={{ fontSize: 12 }}>{current.project}</span>
                  <span className="rid" style={{ marginLeft: 'auto' }}>{relative(current.createdAt)}</span>
                </div>
                <h2 className="inbox-title">{current.title}</h2>
                {current.triage?.reason && <p className="why"><Wand2 size={14} /> {current.triage.reason}</p>}
                {detail.data?.sources?.slice(0, 2).map((s, i) => (
                  <figure key={i} data-agent={({ Claude: 'claude', Codex: 'codex', Hermes: 'hermes', Antigravity: 'antigravity', Ollama: 'ollama', Gemini: 'gemini' })[s.agent] || 'other'}>
                    <blockquote className="quote">{s.quote || detail.data.body}</blockquote>
                    <figcaption className="quote-meta">
                      <Agent name={s.agent} /> {s.conversation_title && <span>{s.conversation_title.slice(0, 70)}</span>}
                      {s.conversation && <Link className="link" to={`/arsiv/konusma/${s.conversation}?tur=${s.turn ?? 0}`}><ExternalLink size={11} /> Bağlamında oku</Link>}
                    </figcaption>
                  </figure>
                ))}
                {!detail.data?.sources?.length && detail.data && <blockquote className="quote">{detail.data.body}</blockquote>}
                {detail.data?.sources_total > 1 && <p className="muted" style={{ fontSize: 12 }}>Bu ifade {num(detail.data.sources_total)} ayrı yerde geçiyor.</p>}
                <div className="field">
                  <span>Onaylarsan hangi tür olarak kaydedilsin?</span>
                  <Segmented label="Tür" value={kind || kindLabel(current.kind)} onChange={setKind} items={KIND_OPTIONS.slice(0, 5).map((k) => ({ value: k, label: k }))} />
                </div>
                <div className="inbox-actions">
                  <Button variant="primary" icon={Check} onClick={() => decide(current, 'approve')}>Onayla <Kbd>A</Kbd></Button>
                  <Button icon={X} onClick={() => decide(current, 'reject')}>Hafızaya alma <Kbd>R</Kbd></Button>
                  <Button variant="quiet" icon={Pencil} onClick={() => openPanel('record', current.id)}>Düzenle <Kbd>E</Kbd></Button>
                  <Button variant="quiet" icon={ArrowDown} onClick={() => setIndex((i) => Math.min(i + 1, items.length - 1))}>Sonra <Kbd>J</Kbd></Button>
                </div>
              </>
            )}
          </div>
        </div>
      )}
      <AutoDecisions />
    </div>
  );
}

function TriageSummary({ remaining }) {
  const toast = useToast();
  const { data } = useQuery('v3/triage?limit=1', '/api/v3/triage', { query: { limit: 1 } });
  const c = data?.counts || {};
  const auto = (c.approve || 0) + (c.dismiss || 0) + (c.merged || 0);
  const [busy, setBusy] = useState(false);
  async function rerun() {
    setBusy(true);
    try {
      const r = await post('/api/v3/triage/run');
      invalidate('');
      toast(r.pending ? `${r.pending} yeni aday ayıklandı` : 'Ayıklanacak yeni aday yok');
    } catch (e) { toast(e.message, { tone: 'error' }); } finally { setBusy(false); }
  }
  return (
    <div className="triage-band">
      <div className="triage-copy">
        <span className="teaser-icon"><Sparkles /></span>
        <div>
          <strong>{auto ? `GabiOS ${num(auto)} adayı kendisi ayıkladı.` : 'Yeni adaylar önce otomatik ayıklanır.'}</strong>
          <p className="muted">Geçmiş konuşmalardaki tek seferlik talimatları, soruları ve ajan günlüklerini eler; kısa ve kalıcı kurallarını onaylar. Sana yalnızca belirsiz {num(remaining)} kayıt kalır. Her karar geri alınabilir.</p>
        </div>
      </div>
      <dl className="triage-stats">
        <div><dt>Onaylandı</dt><dd className="tnum">{num(c.approve || 0)}</dd></div>
        <div><dt>Hafızaya alınmadı</dt><dd className="tnum">{num(c.dismiss || 0)}</dd></div>
        <div><dt>Birleştirildi</dt><dd className="tnum">{num(c.merged || 0)}</dd></div>
        <div><dt>Sana kaldı</dt><dd className="tnum attention">{num(remaining)}</dd></div>
      </dl>
      <Button size="sm" variant="quiet" icon={Wand2} busy={busy} onClick={rerun}>Yeniden ayıkla</Button>
    </div>
  );
}

function AutoDecisions() {
  const toast = useToast();
  const [filter, setFilter] = useState('approve');
  const { data } = useQuery('v3/triage?limit=300', '/api/v3/triage', { query: { limit: 300 } });
  const items = (data?.items || []).filter((i) => i.triage.verdict === filter);
  const [show, setShow] = useState(12);
  async function undo(item) {
    try {
      await post(`/api/v3/records/${encodeURIComponent(item.id)}/triage-undo`, { expectedRevision: item.revision });
      invalidate('');
      toast('Gelen kutusuna geri alındı');
    } catch (e) { toast(e.message, { tone: 'error' }); }
  }
  if (!data?.items?.length) return null;
  return (
    <section className="section">
      <div className="section-head">
        <h2>Otomatik kararlar</h2><span className="spacer" />
        <Segmented label="Karar türü" value={filter} onChange={(v) => { setFilter(v); setShow(12); }} items={[
          { value: 'approve', label: `Onaylanan ${data.counts.approve || 0}` },
          { value: 'dismiss', label: `Alınmayan ${data.counts.dismiss || 0}` },
          { value: 'merged', label: `Birleşen ${data.counts.merged || 0}` },
        ]} />
      </div>
      <div className="panel list">
        {items.slice(0, show).map((item) => (
          <div key={item.id} className="item" style={{ gridTemplateColumns: 'minmax(0,1fr) auto' }}>
            <button type="button" className="item-main" style={{ textAlign: 'left' }} onClick={() => openPanel('record', item.id)}>
              <span className="item-title">{item.title}</span>
              <span className="item-sub">{item.project} · {item.triage.reason}</span>
            </button>
            {filter !== 'merged' && <Button size="sm" variant="quiet" icon={Undo2} onClick={() => undo(item)}>Geri al</Button>}
          </div>
        ))}
      </div>
      {items.length > show && <div><Button size="sm" onClick={() => setShow((s) => s + 30)}>{items.length - show} tane daha göster</Button></div>}
    </section>
  );
}

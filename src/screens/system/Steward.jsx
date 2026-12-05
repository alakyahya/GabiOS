import React, { useState } from 'react';
import { Play, Undo2, Bot, KeyRound, Brush, CheckCircle2, CircleSlash, MinusCircle } from 'lucide-react';
import { useQuery, invalidate } from '../../lib/store.js';
import { post } from '../../lib/api.js';
import { relative, num, fullDate } from '../../lib/format.js';
import { Button, Badge, Empty, Skeleton, Segmented, Field, useToast, Notice } from '../../ui/index.jsx';
import { openPanel } from '../../shell/ui-state.js';
import { navigate } from '../../lib/router.js';

const JOB = { inbox: 'Gelen kutusu', projects: 'Proje kartı', duplicates: 'Tekrar' };
const ACTION = {
  approve: { label: 'Onayladı', icon: CheckCircle2, tone: 'ok' },
  dismiss: { label: 'Hafızaya almadı', icon: CircleSlash, tone: '' },
  merge: { label: 'Birleştirdi', icon: MinusCircle, tone: 'info' },
  fill_project: { label: 'Kartı doldurdu', icon: Bot, tone: 'stamp' },
};

/** Kâhya: the background agent that decides, merges and fills in, with an undo for every action. */
export function Steward() {
  const toast = useToast();
  const { data, loading, reload } = useQuery('steward', '/api/steward');
  const { data: art } = useQuery('day-art/status', '/api/day-art/status');
  const [filter, setFilter] = useState('all');
  if (loading || !data) return <Skeleton rows={6} />;
  const state = data.state;
  const actions = data.actions.filter((a) => filter === 'all' || a.job === filter);
  async function run() {
    try {
      await post('/api/steward/run');
      toast('Kâhya çalışmaya başladı');
      setTimeout(reload, 1500);
    } catch (error) { toast(error.message, { tone: 'error' }); }
  }
  async function toggle(auto) {
    try { await post('/api/steward/settings', { auto }); reload(); } catch (error) { toast(error.message, { tone: 'error' }); }
  }
  async function undo(action) {
    try {
      await post(`/api/steward/actions/${action.id}/undo`);
      invalidate('');
      toast('Geri alındı');
    } catch (error) { toast(error.message, { tone: 'error' }); }
  }
  return (
    <div style={{ display: 'grid', gap: 24 }}>
      <section className="steward-hero panel panel-pad">
        <div className="steward-mark" aria-hidden="true"><Bot /></div>
        <div style={{ display: 'grid', gap: 6, minWidth: 0 }}>
          <h2 style={{ fontSize: 'var(--t-lg)' }}>Kâhya {state.running ? <Badge tone="stamp" dot>{JOB[state.job] || 'çalışıyor'}</Badge> : state.auto ? <Badge tone="ok" dot>Etkin</Badge> : <Badge>Duraklatıldı</Badge>}</h2>
          <p className="muted" style={{ fontSize: 13, maxWidth: '70ch' }}>
            {state.interval_hours} saatte bir uyanır. Gelen kutusunda kalan belirsiz kayıtlara karar verir, aynı kararı tekrarlayan kayıtları birleştirir,
            boş proje kartlarını son konuşmalardan doldurur. Senin yazdığın metne dokunmaz; yaptığı her şeyi aşağıda gerekçesiyle görür, tek tıkla geri alırsın.
          </p>
          <span className="muted" style={{ fontSize: 12 }}>
            {state.last_run ? `Son çalışma ${relative(state.last_run)}` : 'Henüz çalışmadı'}{state.next_run ? ` · sonraki ${relative(state.next_run).replace(' önce', ' sonra')}` : ''} · model: {state.model}
          </span>
          {state.last_error && <span className="day-art-error">{state.last_error}</span>}
        </div>
        <div className="steward-actions">
          <Button variant="primary" icon={Play} busy={state.running} onClick={run}>Şimdi çalıştır</Button>
          <Segmented label="Otomatik çalışma" value={state.auto ? 'on' : 'off'} onChange={(v) => toggle(v === 'on')} items={[{ value: 'on', label: 'Açık' }, { value: 'off', label: 'Kapalı' }]} />
        </div>
      </section>
      <ClaudeConnection status={data.claude} art={art} />
      <section className="section">
        <div className="section-head">
          <h2>Kâhya günlüğü</h2><span className="spacer" />
          <Segmented label="İş türü" value={filter} onChange={setFilter} items={[{ value: 'all', label: 'Hepsi' }, { value: 'inbox', label: 'Kararlar' }, { value: 'duplicates', label: 'Tekrarlar' }, { value: 'projects', label: 'Projeler' }]} />
        </div>
        {actions.length ? (
          <div className="panel list">
            {actions.map((a) => {
              const info = ACTION[a.action] || { label: a.action, icon: Bot, tone: '' };
              return (
                <div key={a.id} className="item steward-row" data-undone={Boolean(a.undone_at)}>
                  <span className="item-lead"><info.icon /></span>
                  <button type="button" className="item-main" style={{ textAlign: 'left' }} onClick={() => (a.job === 'projects' ? navigate(`/projeler/${a.target_id}`) : openPanel('record', a.target_id))}>
                    <span className="item-title">{a.target_title || a.target_id}</span>
                    <span className="item-sub">{a.reason}{a.job === 'projects' && a.after?.purpose ? ` — “${a.after.purpose}”` : ''}</span>
                  </button>
                  <span className="item-meta">
                    <Badge tone={info.tone}>{info.label}</Badge>
                    <span title={fullDate(a.at)}>{relative(a.at)}</span>
                    {a.undone_at ? <span className="muted">geri alındı</span> : <Button size="sm" variant="quiet" icon={Undo2} onClick={() => undo(a)}>Geri al</Button>}
                  </span>
                </div>
              );
            })}
          </div>
        ) : <Empty icon={Bot} title="Henüz bir işlem yok">Kâhya ilk çalışmasında gelen kutusuna ve proje kartlarına bakacak.</Empty>}
      </section>
    </div>
  );
}

export function ClaudeConnection({ status, art }) {
  const toast = useToast();
  const [key, setKey] = useState('');
  const [busy, setBusy] = useState(false);
  async function save(value) {
    setBusy(true);
    try {
      await post('/api/v3/claude/key', { key: value });
      setKey('');
      invalidate('steward');
      toast(value ? 'API anahtarı kaydedildi; önce o kullanılacak' : 'API anahtarı kaldırıldı');
    } catch (error) { toast(error.message, { tone: 'error' }); } finally { setBusy(false); }
  }
  const resting = status.api_key_resting_seconds > 0;
  return (
    <section className="grid-2" id="claude">
      <div className="panel panel-pad section">
        <div className="section-head"><span className="label">Claude bağlantısı</span></div>
        <ol className="route-list">
          <li data-on={status.api_key === 'configured' && !resting}>
            <KeyRound size={15} />
            <div><strong>1. API anahtarı</strong><span className="muted">{status.api_key === 'missing' ? 'Tanımlı değil' : resting ? `${status.api_key_reason} · ${Math.ceil(status.api_key_resting_seconds / 60)} dk sonra yeniden denenecek` : 'Hazır · önce bu kullanılır'}</span></div>
          </li>
          <li data-on={status.session === 'available'}>
            <Bot size={15} />
            <div><strong>2. Claude oturumu</strong><span className="muted">{status.session === 'available' ? 'Claude Code bulundu · anahtar yoksa ya da kotası bitince bu kullanılır' : 'Claude Code bulunamadı'}</span></div>
          </li>
        </ol>
        <p className="muted" style={{ fontSize: 12 }}>Son istek: {status.last_route === 'api' ? 'API anahtarı' : status.last_route === 'session' ? 'Claude oturumu' : '—'} · bu oturumda {num(status.calls)} çağrı{status.last_error ? ` · son hata: ${status.last_error}` : ''}</p>
      </div>
      <form className="panel panel-pad section" onSubmit={(e) => { e.preventDefault(); if (key.trim()) save(key.trim()); }}>
        <div className="section-head"><span className="label">API anahtarı</span></div>
        <Field label="Anthropic API anahtarı" hint="Yalnızca bu bilgisayarda data/anthropic-api-key.txt içinde saklanır; geri gösterilmez. Kotası bitince Claude oturumuna geçilir.">
          <input className="input" id="anthropic-key" type="password" autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)} placeholder={status.api_key === 'configured' ? '•••••• kayıtlı' : 'sk-ant-…'} />
        </Field>
        <div className="form-actions" style={{ justifyContent: 'space-between' }}>
          {status.api_key === 'configured' ? <Button size="sm" variant="quiet" onClick={() => save('')} busy={busy}>Anahtarı kaldır</Button> : <span />}
          <Button type="submit" variant="primary" disabled={!key.trim()} busy={busy}>Kaydet</Button>
        </div>
        {art && (
          <Notice icon={Brush}>Günlük çizimler: {art.running ? `şu anda ${art.current} çiziliyor` : art.queue?.length ? `${art.queue.length} gün sırada` : 'beklemede'}. Planı {art.planner}, çizimi {art.illustrator} yapar.</Notice>
        )}
      </form>
    </section>
  );
}

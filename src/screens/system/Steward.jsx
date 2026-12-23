import React, { useState } from 'react';
import { Play, Undo2, Bot, KeyRound, Brush } from 'lucide-react';
import { useQuery } from '../../lib/store.js';
import { at } from '../../lib/data.js';
import { post } from '../../lib/api.js';
import { relative, until, num, fullDate } from '../../lib/format.js';
import { Button, ConfirmButton, Badge, Empty, Skeleton, Segmented, Field, useToast } from '../../ui/index.jsx';
import { openPanel } from '../../shell/ui-state.js';
import { Link, navigate } from '../../lib/router.js';

const JOB = { inbox: 'Gelen kutusu', projects: 'Proje kartı', duplicates: 'Tekrar', list: 'Proje listesi' };
const ACTION = {
  approve: { label: 'Onayladı', tone: 'ok' },
  dismiss: { label: 'Hafızaya almadı', tone: '' },
  merge: { label: 'Birleştirdi', tone: 'info' },
  fill_project: { label: 'Kartı doldurdu', tone: 'stamp' },
  rename_project: { label: 'Adı değişti', tone: 'stamp' },
  merge_project: { label: 'Birleştirildi', tone: 'info' },
  drop_project: { label: 'Listeden çıktı', tone: '' },
};
const aboutProject = (action) => action.job === 'projects' || action.job === 'list';

/** Kâhya: the background agent that decides, merges and fills in, with an undo for every action. */
export function Steward() {
  const toast = useToast();
  const { data, loading } = useQuery(at.steward);
  const [filter, setFilter] = useState('all');
  if (loading || !data) return <Skeleton rows={6} />;
  const state = data.state;
  const actions = data.actions.filter((a) => filter === 'all' || a.job === filter || (filter === 'projects' && aboutProject(a)));
  async function run() {
    try {
      await post('/api/steward/run');
      toast('Kâhya çalışmaya başladı');
    } catch (error) { toast(error.message, { tone: 'error' }); }
  }
  async function toggle(auto) {
    try { await post('/api/steward/settings', { auto }); } catch (error) { toast(error.message, { tone: 'error' }); }
  }
  async function undo(action) {
    try {
      await post(`/api/steward/actions/${action.id}/undo`);
      toast('Geri alındı');
    } catch (error) { toast(error.message, { tone: 'error' }); }
  }
  return (
    <div style={{ display: 'grid', gap: 40 }}>
      <section className="steward-hero panel panel-pad">
        <div style={{ display: 'grid', gap: 8, minWidth: 0 }}>
          <h2>Kâhya {state.running ? <Badge tone="stamp" dot>{JOB[state.job] || 'çalışıyor'}</Badge> : state.auto ? <Badge tone="ok" dot>Etkin</Badge> : <Badge>Duraklatıldı</Badge>}</h2>
          <p style={{ maxWidth: '70ch' }}>
            Yeni konuşmaları okuyup projelerine bağlar, proje listesini ve kartlarını güncel tutar. {state.interval_hours} saatte bir de gelen kutusunda kalan belirsiz
            kayıtlara karar verir, aynı kararı tekrarlayan kayıtları birleştirir. Senin yazdığın metne dokunmaz; yaptığı her şeyi aşağıda gerekçesiyle görür, tek tıkla geri alırsın.
          </p>
          <span className="muted">
            {state.last_run ? `Son çalışma ${relative(state.last_run)}` : 'Henüz çalışmadı'}{state.auto && state.next_run ? `, sonraki ${until(state.next_run)}` : ''}. Model: {state.model}. API anahtarı ve çizimler <Link to="/sistem/ayarlar" className="link">Ayarlar'da</Link>.
          </span>
          {state.last_error && <span className="day-art-error">{state.last_error}</span>}
        </div>
        <div className="steward-actions">
          <Button variant="primary" icon={Play} busy={state.running} onClick={run}>Şimdi çalıştır</Button>
          <Segmented label="Otomatik çalışma" value={state.auto ? 'on' : 'off'} onChange={(v) => toggle(v === 'on')} items={[{ value: 'on', label: 'Açık' }, { value: 'off', label: 'Kapalı' }]} />
        </div>
      </section>
      <section className="section">
        <div className="section-head">
          <h2>Kâhya günlüğü</h2><span className="spacer" />
          <Segmented label="İş türü" value={filter} onChange={setFilter} items={[{ value: 'all', label: 'Hepsi' }, { value: 'inbox', label: 'Kararlar' }, { value: 'duplicates', label: 'Tekrarlar' }, { value: 'projects', label: 'Projeler' }]} />
        </div>
        {actions.length ? (
          <div className="panel list">
            {actions.map((a) => {
              const info = ACTION[a.action] || { label: a.action, tone: '' };
              return (
                <div key={a.id} className="item steward-row" data-undone={Boolean(a.undone_at)}>
                  <button type="button" className="item-main" style={{ textAlign: 'left' }} onClick={() => (aboutProject(a) ? navigate(`/projeler/${a.target_id}`) : openPanel('record', a.target_id))}>
                    <span className="item-title">{a.target_title || a.target_id}{a.job === 'list' && a.after?.title ? ` → ${a.after.title}` : ''}</span>
                    <span className="item-sub">{a.reason}{a.job === 'projects' && a.after?.purpose ? ` “${a.after.purpose}”` : ''}</span>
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

/** The daily drawings: what is being drawn, and the one-time redraw of everything an earlier model made. */
function DrawingJobs({ art }) {
  const toast = useToast();
  const { active, remaining, done, under_way: underWay, spent_usd: spent, estimate_usd: estimate } = art.redraw;
  const dollars = (n) => `${n.toLocaleString('tr-TR', { minimumFractionDigits: n < 10 ? 2 : 0, maximumFractionDigits: n < 10 ? 2 : 0 })} $`;
  async function redraw(start) {
    try {
      await post('/api/day-art/redraw', { start });
      toast(start ? `${num(remaining)} çizim arka planda yeniden yapılacak` : 'Yeniden çizim durduruldu');
    } catch (error) { toast(error.message, { tone: 'error' }); }
  }
  return (
    <div className="panel panel-pad section" style={{ gridColumn: '1 / -1' }}>
      <div className="section-head"><span className="label">Günlük çizimler</span><span className="spacer" />
        {active && remaining > 0
          ? <Button size="sm" onClick={() => redraw(false)}>Durdur</Button>
          : remaining > 0 && <ConfirmButton size="sm" icon={Brush} confirmLabel={`${num(remaining)} çizim, yaklaşık ${dollars(estimate)}. Başlasın mı?`} onConfirm={() => redraw(true)}>Eski çizimleri yeniden çiz</ConfirmButton>}
      </div>
      <p>{art.running ? `Şu anda ${art.current} çiziliyor.` : art.queue?.length ? `${art.queue.length} gün sırada.` : 'Sırada çizim yok.'} Çizen model {art.model}. {remaining > 0 ? `${num(done)} çizim bu modelle yapıldı, ${num(remaining)} çizim eski modelden.` : 'Bütün çizimler bu modelle yapıldı.'}</p>
      {active && underWay > 0 && <p className="muted">{num(underWay)} çizim Anthropic'in toplu kuyruğunda, yarı fiyatına. Bir grup genelde bir saat içinde gelir. Şu ana kadar {dollars(spent)}, kalan için yaklaşık {dollars(estimate)}.</p>}
      {active && remaining > 0 && <span className="meter"><i style={{ width: `${(done / (done + remaining)) * 100}%` }} /></span>}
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
            <div><strong>API anahtarı</strong><span className="muted">{status.api_key === 'missing' ? 'Tanımlı değil' : resting ? `${status.api_key_reason} · ${Math.ceil(status.api_key_resting_seconds / 60)} dk sonra yeniden denenecek` : 'Hazır, önce bu kullanılır'}</span></div>
          </li>
          <li data-on={status.session === 'available'}>
            <Bot size={15} />
            <div><strong>Claude oturumu</strong><span className="muted">{status.session === 'available' ? 'Claude Code bulundu; anahtar yoksa ya da kotası bitince bu kullanılır' : 'Claude Code bulunamadı'}</span></div>
          </li>
        </ol>
        <p className="muted">Son istek: {status.last_route === 'api' ? 'API anahtarı' : status.last_route === 'session' ? 'Claude oturumu' : '—'} · bu oturumda {num(status.calls)} çağrı{status.last_error ? ` · son hata: ${status.last_error}` : ''}</p>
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
      </form>
      {art && <DrawingJobs art={art} />}
    </section>
  );
}

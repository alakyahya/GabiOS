import React, { useState } from 'react';
import { Bot, HeartPulse, HardDrive, Radar, Settings2, Wrench, AlertTriangle, CheckCircle2, Copy, Moon, Sun, Monitor } from 'lucide-react';
import { useQuery, invalidate } from '../../lib/store.js';
import { post } from '../../lib/api.js';
import { navigate } from '../../lib/router.js';
import { AGENT_NOTES } from '../../lib/labels.js';
import { num, relative, bytes, fullDate } from '../../lib/format.js';
import { Tabs, Agent, Empty, Skeleton, ErrorNotice, Button, Badge, Segmented, Field, useToast, Notice } from '../../ui/index.jsx';
import { openPanel } from '../../shell/ui-state.js';
import { usePrefs, setPrefs } from '../../shell/prefs.js';
import { Steward, ClaudeConnection } from './Steward.jsx';

export function System({ tab }) {
  return (
    <div className="page">
      <header className="page-head">
        <div className="row"><h1>Sistem</h1></div>
        <p>Hangi ajanın neyi okuduğu, hafızanın sağlığı, diskte ne kadar yer kaplandığı ve tarama durumu.</p>
      </header>
      <Tabs value={tab} label="Sistem bölümleri" onChange={(v) => navigate({ agents: '/sistem', steward: '/sistem/kahya', health: '/sistem/saglik', storage: '/sistem/depolama', sources: '/sistem/kaynaklar', settings: '/sistem/ayarlar' }[v])} items={[
        { value: 'agents', label: 'Ajanlar' }, { value: 'steward', label: 'Kâhya' }, { value: 'health', label: 'Hafıza sağlığı' }, { value: 'storage', label: 'Depolama' },
        { value: 'sources', label: 'Kaynaklar' }, { value: 'settings', label: 'Ayarlar' },
      ]} />
      {tab === 'agents' && <Agents />}
      {tab === 'steward' && <Steward />}
      {tab === 'health' && <Health />}
      {tab === 'storage' && <Storage />}
      {tab === 'sources' && <Sources />}
      {tab === 'settings' && <Settings />}
    </div>
  );
}

function Agents() {
  const { data, loading, error, reload } = useQuery('v2/agent-activity', '/api/v2/agent-activity');
  if (loading) return <Skeleton rows={5} />;
  if (error) return <ErrorNotice error={error} onRetry={reload} />;
  const agents = data?.agents || [];
  return (
    <div style={{ display: 'grid', gap: 28 }}>
      <div className="agent-grid">
        {agents.map((a) => (
          <article key={a.agent} className="agent-card" data-agent={({ Claude: 'claude', Codex: 'codex', Hermes: 'hermes', Antigravity: 'antigravity', Ollama: 'ollama', Gemini: 'gemini' })[a.agent] || 'other'}>
            <header>
              <span className="agent-mark" aria-hidden="true">{a.agent.slice(0, 1)}</span>
              <div><h3>{a.agent}</h3><span className="muted">{AGENT_NOTES[a.agent] || (a.aliases?.length ? a.aliases.join(', ') : 'Yerel istemci')}</span></div>
              {a.open_sessions > 0 && <Badge tone="ok" dot>{a.open_sessions} açık oturum</Badge>}
            </header>
            <dl className="agent-stats">
              <div><dt>Konuşma</dt><dd className="tnum">{num(a.source_conversations)}</dd></div>
              <div><dt>Bağlam okuma</dt><dd className="tnum">{num(a.context_reads)}</dd></div>
              <div><dt>Hafızaya yazma</dt><dd className="tnum">{num(a.memory_writes)}</dd></div>
            </dl>
            <footer className="muted">
              {a.last_context_read ? `Son bağlam okuması ${relative(a.last_context_read)}` : 'Henüz GabiOS bağlamı okumadı'}
            </footer>
            <Button size="sm" variant="quiet" onClick={() => navigate(`/arsiv?ajan=${encodeURIComponent(a.agent)}`)}>Konuşmalarını aç</Button>
          </article>
        ))}
      </div>
      <Notice icon={Bot}>
        Ajanlar GabiOS'a <code>memory_context</code> ve <code>memory_session_open</code> araçlarıyla bağlanır. Bir ajanın bağlam okuması, modelin o bağlamı uyguladığını kanıtlamaz; yalnızca ona ulaştığını gösterir.
      </Notice>
      <section className="section">
        <div className="section-head"><h2>Son bağlam okumaları</h2></div>
        {data.recent_context?.length ? (
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>Ne zaman</th><th>Ajan</th><th>Proje</th><th className="num">Dönen kayıt</th><th className="num">Tahmini token</th></tr></thead>
              <tbody>
                {data.recent_context.map((r, i) => (
                  <tr key={i} onClick={() => r.note_ids[0] && openPanel('record', r.note_ids[0])}>
                    <td className="muted" title={fullDate(r.at)}>{relative(r.at)}</td><td><Agent name={r.agent} /></td><td>{r.project}</td>
                    <td className="num">{r.note_ids.length}</td><td className="num">{num(r.returned_tokens)} / {num(r.budget)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <Empty title="Henüz bağlam okuması yok" />}
      </section>
    </div>
  );
}

function Health() {
  const { data, loading } = useQuery('v2/memory-health', '/api/v2/memory-health');
  const { data: triage } = useQuery('v3/triage?limit=1', '/api/v3/triage', { query: { limit: 1 } });
  if (loading) return <Skeleton rows={5} />;
  const c = data?.counts || {};
  const rows = [
    ['valid', 'Geçerli (ajan bağlamında)', 'ok'], ['review', 'İncelemede', 'warn'], ['draft', 'Taslak', ''],
    ['superseded', 'Yerine yenisi geçti', ''], ['expired', 'Süresi doldu', 'warn'], ['scheduled', 'İleride başlayacak', 'info'], ['excluded', 'Hafızaya alınmadı', ''],
  ];
  const total = Object.values(c).reduce((s, n) => s + n, 0) || 1;
  return (
    <div className="grid-2">
      <section className="panel panel-pad section">
        <div className="section-head"><span className="label">Kayıtların durumu</span><span className="count">{num(data.total)} kayıt</span></div>
        <div style={{ display: 'grid', gap: 10 }}>
          {rows.filter(([k]) => c[k]).map(([key, label, tone]) => (
            <div key={key} className="bar-row">
              <span>{label}</span>
              <span className="meter"><i style={{ width: `${(c[key] / total) * 100}%`, background: tone ? `var(--${tone})` : 'var(--ink-4)' }} /></span>
              <span className="tnum mono">{num(c[key])}</span>
            </div>
          ))}
        </div>
      </section>
      <section className="panel panel-pad section">
        <div className="section-head"><span className="label">Otomatik ayıklama</span></div>
        <p className="muted" style={{ fontSize: 13 }}>Geçmiş konuşmalardan çıkan adaylar kurallara göre değerlendirilir; her karar gerekçesiyle saklanır ve geri alınabilir.</p>
        <dl className="triage-stats compact">
          <div><dt>Onaylandı</dt><dd>{num(triage?.counts?.approve || 0)}</dd></div>
          <div><dt>Alınmadı</dt><dd>{num(triage?.counts?.dismiss || 0)}</dd></div>
          <div><dt>Birleşti</dt><dd>{num(triage?.counts?.merged || 0)}</dd></div>
          <div><dt>Geri alındı</dt><dd>{num(triage?.counts?.undone || 0)}</dd></div>
        </dl>
        <Button size="sm" onClick={() => navigate('/hafiza')}>Gelen kutusuna git</Button>
      </section>
      <section className="panel panel-pad section">
        <div className="section-head"><span className="label">Dikkat isteyenler</span></div>
        {data.issues?.length ? (
          <div className="list">
            {data.issues.slice(0, 12).map((i) => (
              <button key={i.id} type="button" className="item" style={{ gridTemplateColumns: '20px minmax(0,1fr)', padding: '8px 0' }} onClick={() => openPanel('record', i.id)}>
                <AlertTriangle size={15} style={{ color: 'var(--warn)' }} />
                <span className="item-main"><span className="item-title">{i.title}</span><span className="item-sub">{i.issue}</span></span>
              </button>
            ))}
            {data.issues.length > 12 && <p className="muted" style={{ fontSize: 12, paddingTop: 8 }}>{data.issues.length - 12} kayıt daha. Çoğu GabiOS içinde elle yazılmış, konuşma kaynağı olmayan kayıtlardır.</p>}
          </div>
        ) : <p className="ok-line"><CheckCircle2 size={15} /> Kaynaksız geçerli kayıt yok.</p>}
      </section>
      <section className="panel panel-pad section">
        <div className="section-head"><span className="label">Çelişkiler</span></div>
        {data.contradictions?.length ? data.contradictions.map((r) => (
          <button key={r.id} type="button" className="item" onClick={() => openPanel('record', r.from_id)}>{r.explanation || `${r.from_id} ↔ ${r.to_id}`}</button>
        )) : <p className="ok-line"><CheckCircle2 size={15} /> İşaretlenmiş çelişki yok.</p>}
      </section>
    </div>
  );
}

function Storage() {
  const toast = useToast();
  const { data, loading, reload } = useQuery('v3/storage', '/api/v3/storage');
  const [busy, setBusy] = useState(false);
  if (loading) return <Skeleton rows={5} />;
  if (!data) return null;
  const items = [
    ...data.databases.map((d) => ({ label: d.label, sub: `${d.name} · ${d.purpose}`, bytes: d.bytes + d.wal_bytes, free: d.free_bytes })),
    ...data.folders.map((f) => ({ label: f.label, sub: f.path.split('\\').slice(-2).join('\\') + (f.files ? ` · ${num(f.files)} dosya` : ''), bytes: f.bytes })),
    ...data.legacy.map((l) => ({ label: 'Eski veritabanı (taşıma öncesi)', sub: `${l.name} · doğrulama için geçici olarak duruyor`, bytes: l.bytes, legacy: true })),
  ].sort((a, b) => b.bytes - a.bytes);
  const max = Math.max(...items.map((i) => i.bytes), 1);
  const comp = data.last_compaction?.conversations;
  async function maintain() {
    setBusy(true);
    try {
      const result = await post('/api/v3/maintenance');
      toast(`Bakım tamamlandı${result.revisions_removed ? ` · ${result.revisions_removed} eski sürüm temizlendi` : ''}`);
      reload();
    } catch (e) { toast(e.message, { tone: 'error' }); } finally { setBusy(false); }
  }
  return (
    <div style={{ display: 'grid', gap: 24 }}>
      <div className="storage-hero panel panel-pad">
        <div><span className="label">Toplam</span><strong className="tnum">{bytes(data.total_bytes)}</strong><span className="muted">veritabanları, yedekler ve derleme</span></div>
        {comp && <div><span className="label">Son sıkıştırma</span><strong className="tnum">{num(comp.snapshots_before)} → {num(comp.conversations)}</strong><span className="muted">konuşma kopyası → oturum</span></div>}
        <div><span className="label">Konuşma</span><strong className="tnum">{num(data.counts.conversations)}</strong><span className="muted">{num(data.counts.aliases)} eski kimlik çözülebilir</span></div>
        <Button icon={Wrench} busy={busy} onClick={maintain}>Bakım yap</Button>
      </div>
      <section className="section">
        <div className="section-head"><h2>Yer kaplayanlar</h2></div>
        <div className="panel panel-pad storage-bars">
          {items.map((item) => (
            <div key={item.label + item.sub} className="storage-row">
              <div className="item-main"><span className="item-title">{item.label}{item.legacy && <Badge tone="warn">Geçici</Badge>}</span><span className="item-sub">{item.sub}</span></div>
              <span className="meter"><i style={{ width: `${(item.bytes / max) * 100}%`, background: item.legacy ? 'var(--warn)' : undefined }} /></span>
              <span className="tnum mono">{bytes(item.bytes)}</span>
            </div>
          ))}
        </div>
      </section>
      <Notice icon={HardDrive}>Konuşmalar oturum başına tek kopya tutulur; Markdown sürümleri sayfa başına son 40 ile sınırlıdır. Bakım her saat kendiliğinden çalışır, eski tarama olaylarını budar ve veritabanı günlüklerini küçültür.</Notice>
    </div>
  );
}

function Sources() {
  const { data, loading } = useQuery('v3/sources', '/api/v3/sources', { query: { limit: 200 } });
  if (loading) return <Skeleton rows={5} />;
  const errors = (data?.items || []).filter((s) => s.status === 'error');
  const st = data?.status || {};
  return (
    <div style={{ display: 'grid', gap: 24 }}>
      <div className="catalog-summary panel panel-pad">
        <div><span className="label">Kaynak dosya</span><strong className="tnum">{num(Object.values(data?.counts || {}).reduce((s, n) => s + n, 0))}</strong><span className="muted">konuşma içeren dosya ve veritabanı</span></div>
        <div><span className="label">Okunamayan</span><strong className="tnum">{num(data?.counts?.error || 0)}</strong><span className="muted">tanınmayan biçim veya bozuk dosya</span></div>
        <div><span className="label">İzlenen klasör</span><strong className="tnum">{num(st.watching || 0)}</strong><span className="muted">yeni oturum dosyası anında fark edilir</span></div>
        <div><span className="label">Son tarama</span><strong>{st.last_scan ? relative(st.last_scan) : st.running ? 'sürüyor' : '—'}</strong><span className="muted">30 saniyede bir değişiklik kontrolü</span></div>
      </div>
      <section className="section">
        <div className="section-head"><h2>Taranan kökler</h2></div>
        <div className="panel list">
          {(data?.roots || []).map((r) => (
            <div key={r.path} className="item" style={{ gridTemplateColumns: 'minmax(0,1fr) auto' }}>
              <span className="item-main"><span className="item-title mono" style={{ fontSize: 13 }}>{r.path}</span></span>
              <span className="item-meta">{r.exists ? `${num(r.files_considered)} dosya incelendi` : <Badge tone="warn">Bulunamadı</Badge>}</span>
            </div>
          ))}
        </div>
      </section>
      {errors.length > 0 && (
        <section className="section">
          <div className="section-head"><h2>Okunamayan kaynaklar</h2><span className="count">{errors.length}</span></div>
          <div className="panel list">
            {errors.slice(0, 50).map((s) => (
              <div key={s.path} className="item" style={{ gridTemplateColumns: 'minmax(0,1fr)' }}>
                <span className="item-main"><span className="item-title mono" style={{ fontSize: 12.5 }}>{s.path}</span><span className="item-sub" style={{ whiteSpace: 'normal' }}>{s.error}</span></span>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}

function ClaudeSettings() {
  const { data: claude } = useQuery('v3/claude', '/api/v3/claude');
  const { data: art } = useQuery('day-art/status', '/api/day-art/status');
  if (!claude) return null;
  return <ClaudeConnection status={claude} art={art} />;
}

function Settings() {
  const toast = useToast();
  const prefs = usePrefs();
  const { data: overview } = useQuery('v3/overview', '/api/v3/overview');
  const command = overview?.cli_command || '';
  return (
    <div style={{ display: 'grid', gap: 16 }}>
    <ClaudeSettings />
    <div className="grid-2">
      <section className="panel panel-pad section">
        <div className="section-head"><span className="label">Görünüm</span></div>
        <div className="field"><span>Tema</span>
          <Segmented label="Tema" value={prefs.theme} onChange={(theme) => setPrefs({ theme })} items={[
            { value: 'system', label: 'Sistem', icon: Monitor }, { value: 'light', label: 'Açık', icon: Sun }, { value: 'dark', label: 'Koyu', icon: Moon },
          ]} />
        </div>
        <div className="field"><span>Yoğunluk</span>
          <Segmented label="Yoğunluk" value={prefs.density} onChange={(density) => setPrefs({ density })} items={[{ value: 'comfortable', label: 'Rahat' }, { value: 'compact', label: 'Sıkı' }]} />
        </div>
        <Field label="Sana nasıl hitap edelim?"><input className="input" id="pref-name" value={prefs.displayName ?? overview?.owner_name ?? ''} onChange={(e) => setPrefs({ displayName: e.target.value })} /></Field>
        <p className="muted" style={{ fontSize: 12 }}>Bu tercihler yalnızca bu tarayıcıda saklanır.</p>
      </section>
      <section className="panel panel-pad section">
        <div className="section-head"><span className="label">Ortak hafıza kasası</span></div>
        <p style={{ fontSize: 13 }}>Kayıtlar Obsidian ile düzenlenebilen Markdown dosyalarında da tutulur. Dışarıdan yapılan değişiklik yaklaşık iki saniyede buraya gelir.</p>
        <code className="code-line">{overview?.vault || '…'}</code>
        <div className="section-head" style={{ marginTop: 8 }}><span className="label">MCP kullanılamıyorsa</span></div>
        <code className="code-line">{command}</code>
        <div><Button size="sm" icon={Copy} onClick={async () => { try { await navigator.clipboard.writeText(command); toast('Komut kopyalandı'); } catch { toast('Kopyalanamadı', { tone: 'error' }); } }}>Komutu kopyala</Button></div>
      </section>
    </div>
    </div>
  );
}

import React, { useMemo, useState } from 'react';
import { Plus, LayoutGrid, List, Search, FolderOpen, RefreshCw } from 'lucide-react';
import { useQuery, invalidate } from '../../lib/store.js';
import { post } from '../../lib/api.js';
import { Link, useLocation, setParams, navigate } from '../../lib/router.js';
import { PROJECT_STATE } from '../../lib/labels.js';
import { relative, num } from '../../lib/format.js';
import { Button, Segmented, Badge, Empty, Skeleton, ErrorNotice, useToast } from '../../ui/index.jsx';
import { openComposer } from '../../shell/ui-state.js';

const STATE_TONE = { active: 'ok', planned: 'info', paused: 'warn', completed: 'stamp', unknown: '' };

/** The user's own state wins; otherwise activity is read from the conversations. */
export function activity(project) {
  if (project.state && project.state !== 'unknown') return { label: PROJECT_STATE[project.state], tone: STATE_TONE[project.state] };
  if (!project.last) return { label: 'Henüz hareket yok', tone: '' };
  const days = (Date.now() - new Date(project.last).getTime()) / 864e5;
  if (days < 7) return { label: 'Bu hafta aktif', tone: 'ok', derived: true };
  if (days < 30) return { label: `${Math.round(days / 7)} haftadır sessiz`, tone: '', derived: true };
  return { label: `${Math.round(days / 30)} aydır sessiz`, tone: 'outline', derived: true };
}

function ScanLine() {
  const { data } = useQuery('v3/projects/scan', '/api/v3/projects/scan');
  return (
    <p>
      Projeler <code>{data?.workspace || 'GabiWorkspace'}</code> klasöründen kendiliğinden bulunur ve {data?.interval_minutes || 30} dakikada bir yeniden taranır.
      {' '}{data?.running ? 'Şu an taranıyor.' : data?.last_run ? `Son tarama ${relative(data.last_run)}.` : ''} Kartları Kâhya konuşmalardan ve klasörlerden güncel tutar.
    </p>
  );
}

function ScanButton() {
  const toast = useToast();
  const [busy, setBusy] = React.useState(false);
  async function scan() {
    setBusy(true);
    try {
      const result = await post('/api/v3/projects/scan');
      invalidate('');
      toast(result.created ? `${result.created} yeni proje eklendi` : `${result.folders || 0} klasör tarandı; yeni proje yok`);
    } catch (error) { toast(error.message, { tone: 'error' }); } finally { setBusy(false); }
  }
  return <Button icon={RefreshCw} busy={busy} onClick={scan}>Şimdi tara</Button>;
}

export function Projects() {
  const location = useLocation();
  const view = location.search.get('gorunum') || 'grid';
  const [query, setQuery] = useState('');
  const { data, loading, error, reload } = useQuery('v2/workspace', '/api/v2/workspace');
  const { data: stats } = useQuery('v3/projects', '/api/v3/projects');

  const projects = useMemo(() => {
    const tasks = data?.tasks || [];
    return (data?.projects || []).map((p) => {
      const own = tasks.filter((t) => t.project_id === p.id && !t.archived);
      const s = stats?.projects?.[p.title] || {};
      return {
        ...p,
        open: own.filter((t) => t.status !== 'done').length,
        blocked: own.filter((t) => t.status === 'blocked').length,
        done: own.filter((t) => t.status === 'done').length,
        records: s.records || 0,
        conversations: s.conversations || 0,
        group: s.group || p.group,
        missing: s.folder_missing,
        topAgent: s.top_agent,
        last: s.last_activity || p.updatedAt,
      };
    }).filter((p) => !query || p.title.toLocaleLowerCase('tr-TR').includes(query.toLocaleLowerCase('tr-TR')))
      .sort((a, b) => (b.last || '').localeCompare(a.last || ''));
  }, [data, stats, query]);

  return (
    <div className="page">
      <header className="page-head">
        <div className="row">
          <h1>Projeler</h1>
          <div className="actions">
            <ScanButton />
            <Link to="/projeler/isler" className="btn">Tüm işler</Link>
            <Button variant="primary" icon={Plus} onClick={() => openComposer('project')}>Yeni proje</Button>
          </div>
        </div>
        <ScanLine />
      </header>
      <div className="toolbar">
        <div className="search-input" style={{ flex: 1, maxWidth: 320 }}>
          <Search aria-hidden="true" />
          <input className="input" id="project-search" placeholder="Proje ara" value={query} onChange={(e) => setQuery(e.target.value)} />
        </div>
        <Segmented label="Görünüm" value={view} onChange={(v) => setParams({ gorunum: v === 'grid' ? null : v })}
          items={[{ value: 'grid', label: 'Kart', icon: LayoutGrid }, { value: 'list', label: 'Liste', icon: List }]} />
      </div>
      <ErrorNotice error={error} onRetry={reload} />
      {loading ? <Skeleton rows={6} /> : !projects.length ? (
        <Empty center icon={FolderOpen} title={query ? 'Eşleşen proje yok' : 'Henüz proje yok'} action={<Button variant="primary" icon={Plus} onClick={() => openComposer('project')}>Proje oluştur</Button>}>
          Konuşmalarda geçen proje adları burada kendiliğinden belirir.
        </Empty>
      ) : view === 'grid' ? (
        <div className="project-grid">
          {projects.map((p) => (
            <Link key={p.id} to={`/projeler/${p.id}`} className="project-card">
              <div className="project-card-top">
                <span className="glyph">{p.title.slice(0, 1).toLocaleUpperCase('tr-TR')}</span>
                <Badge tone={activity(p).tone} title={activity(p).derived ? 'Konuşmalardan çıkarıldı' : undefined}>{activity(p).label}</Badge>
              </div>
              <h3>{p.title}</h3>
              {(p.group || p.missing) && <span className="project-group">{p.missing ? 'Klasörü bulunamadı' : p.group}</span>}
              <p className={p.next_step || p.purpose ? '' : 'muted'}>{p.next_step ? <><span className="label" style={{ marginRight: 6 }}>Sıradaki</span>{p.next_step}</> : p.purpose || (p.topAgent ? `Çoğunlukla ${p.topAgent} ile çalışıldı. Amaç ve sıradaki adım henüz yazılmadı.` : 'Amaç ve sıradaki adım henüz yazılmadı.')}</p>
              <div className="project-card-foot">
                <span><b className="tnum">{num(p.open)}</b> açık iş{p.blocked ? <em> · {p.blocked} engelli</em> : null}</span>
                <span><b className="tnum">{num(p.records)}</b> kayıt</span>
                <span><b className="tnum">{num(p.conversations)}</b> konuşma</span>
                <span className="muted">{p.last ? relative(p.last) : ''}</span>
              </div>
            </Link>
          ))}
        </div>
      ) : (
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th>Proje</th><th>Durum</th><th>Sıradaki adım</th><th className="num">Açık iş</th><th className="num">Kayıt</th><th className="num">Konuşma</th><th>Son hareket</th></tr></thead>
            <tbody>
              {projects.map((p) => (
                <tr key={p.id} onClick={() => navigate(`/projeler/${p.id}`)}>
                  <td><Link to={`/projeler/${p.id}`} onClick={(e) => e.stopPropagation()}><b>{p.title}</b></Link></td>
                  <td><Badge tone={activity(p).tone} title={activity(p).derived ? 'Konuşmalardan çıkarıldı' : undefined}>{activity(p).label}</Badge></td>
                  <td className="muted" style={{ maxWidth: 360 }}>{p.next_step || '—'}</td>
                  <td className="num">{p.open}</td><td className="num">{p.records}</td><td className="num">{p.conversations}</td>
                  <td className="muted">{p.last ? relative(p.last) : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

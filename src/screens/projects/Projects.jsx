import React, { useMemo, useState } from 'react';
import { Plus, List, Table2, Search, FolderKanban } from 'lucide-react';
import { useQuery } from '../../lib/store.js';
import { at } from '../../lib/data.js';
import { post } from '../../lib/api.js';
import { Link, useLocation, setParams, navigate } from '../../lib/router.js';
import { PROJECT_STATE } from '../../lib/labels.js';
import { relative, num } from '../../lib/format.js';
import { Button, Section, Segmented, Badge, Empty, Skeleton, ErrorNotice, useToast } from '../../ui/index.jsx';
import { openComposer } from '../../shell/ui-state.js';
import { usePrefs } from '../../shell/prefs.js';
import { answersTo } from './ChooseProject.jsx';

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

/** Where the list comes from, and whether Claude has read everything. */
function Reading() {
  const toast = useToast();
  const { data } = useQuery(at.projectReading);
  async function read() {
    try {
      await post(at.projectReading);
      toast('Claude bekleyen konuşmaları okuyor');
    } catch (error) { toast(error.message, { tone: 'error' }); }
  }
  const waiting = data && data.waiting > 0 && !data.running;
  return (
    <>
      <p>
        {data?.alone ? 'Claude bağlı olmadığı için şimdilik her çalışma klasörü bir proje sayılıyor. Bağlandığında projeler konuşmalarından bulunur.'
          : 'Konuşmalarından kendiliğinden bulunur: Claude neyin üzerinde çalıştığına bakar, her konuşmayı projesine bağlar. Klasör adları proje sayılmaz.'}
        {data?.running && <> Şu an okunuyor{data.left > 0 && <>, {num(data.left)} konuşma kaldı</>}.</>}
        {waiting && data.available && <> Okunmayı bekleyen {num(data.waiting)} konuşma var. <button type="button" className="link" onClick={read}>Şimdi oku</button></>}
        {waiting && !data.available && !data.alone && <> Claude'a şu an ulaşılamıyor; bekleyen {num(data.waiting)} konuşma ulaşılınca okunacak.</>}
      </p>
      {data?.error && <p className="muted">Son okuma tamamlanamadı, yeniden denenecek: {data.error}</p>}
    </>
  );
}

const AGES = [['Bu hafta', 7], ['Bu ay', 30], ['Son üç ay', 90]];
const ageLabel = (last) => {
  if (!last) return 'Hareketsiz';
  const days = (Date.now() - new Date(last).getTime()) / 864e5;
  return AGES.find(([, limit]) => days < limit)?.[0] || 'Daha eski';
};

function LedgerRow({ project: p }) {
  const facts = [p.open && `${num(p.open)} açık iş`, p.records && `${num(p.records)} kayıt`, p.conversations && `${num(p.conversations)} konuşma`].filter(Boolean);
  const state = p.state && p.state !== 'unknown' && p.state !== 'active' ? activity(p) : null;
  return (
    <Link to={`/projeler/${p.id}`} className="ledger-row">
      <span className="ledger-name">
        <h3>{p.title}</h3>
        {typeof p.match === 'string' && <span className="muted">{p.match}</span>}
      </span>
      <span className="ledger-text">
        {p.next_step ? <><b>Sırada:</b> {p.next_step}</> : p.purpose || <span className="muted">Amaç ve sıradaki adım yazılmadı.</span>}
      </span>
      <span className="ledger-facts">
        {state && <Badge tone={state.tone}>{state.label}</Badge>}
        {p.blocked > 0 && <Badge tone="risk">{p.blocked} engelli iş</Badge>}
        <span>{facts.join(', ')}</span>
        <span>{p.last ? relative(p.last) : ''}</span>
      </span>
    </Link>
  );
}

export function Projects() {
  const location = useLocation();
  const view = location.search.get('gorunum') === 'list' ? 'list' : 'ledger';
  const { pinnedProjects } = usePrefs();
  const [query, setQuery] = useState('');
  const { data, loading, error, reload } = useQuery(at.workspace);
  const { data: stats } = useQuery(at.projectStats);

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
        match: answersTo(p, query),
        last: s.last_activity || p.updatedAt,
      };
    }).filter((p) => p.match)
      .sort((a, b) => (b.last || '').localeCompare(a.last || ''));
  }, [data, stats, query]);
  const groups = useMemo(() => {
    const map = new Map();
    for (const p of projects) {
      const label = pinnedProjects.includes(p.id) ? 'Sabitlenenler' : ageLabel(p.last);
      map.set(label, [...(map.get(label) || []), p]);
    }
    return [...map].sort(([a], [b]) => (b === 'Sabitlenenler') - (a === 'Sabitlenenler'));
  }, [projects, pinnedProjects]);

  return (
    <div className="page">
      <header className="page-head">
        <div className="row">
          <h1>Projeler</h1>
          <div className="actions">
            <Link to="/projeler/isler" className="btn">Tüm işler</Link>
            <Button variant="primary" icon={Plus} onClick={() => openComposer('project')}>Yeni proje</Button>
          </div>
        </div>
        <Reading />
      </header>
      <div className="toolbar">
        <div className="search-input" style={{ flex: 1, maxWidth: 420 }}>
          <Search aria-hidden="true" />
          <input className="input" id="project-search" placeholder="Proje ara" value={query} onChange={(e) => setQuery(e.target.value)} />
        </div>
        <Segmented label="Görünüm" value={view} onChange={(v) => setParams({ gorunum: v === 'ledger' ? null : v })}
          items={[{ value: 'ledger', label: 'Liste', icon: List }, { value: 'list', label: 'Tablo', icon: Table2 }]} />
      </div>
      <ErrorNotice error={error} onRetry={reload} />
      {loading ? <Skeleton rows={6} /> : !projects.length ? (
        <Empty center icon={FolderKanban} title={query ? 'Eşleşen proje yok' : 'Henüz proje yok'} action={<Button variant="primary" icon={Plus} onClick={() => openComposer('project')}>Proje oluştur</Button>}>
          Ajanlarla üzerinde çalıştığın projeler burada kendiliğinden belirir.
        </Empty>
      ) : view === 'ledger' ? (
        <div className="ledger">
          {groups.map(([label, items]) => (
            <Section key={label} title={label} actions={<span className="count">{items.length} proje</span>}>
              <div className="list">{items.map((p) => <LedgerRow key={p.id} project={p} />)}</div>
            </Section>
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

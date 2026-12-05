import React, { useEffect, useState } from 'react';
import { Pin, PinOff, Plus, Archive, MessageSquare, FileText, History, Save } from 'lucide-react';
import { useQuery, invalidate } from '../../lib/store.js';
import { patch, del } from '../../lib/api.js';
import { Link, useLocation, setParams, navigate } from '../../lib/router.js';
import { PROJECT_STATE, kindLabel } from '../../lib/labels.js';
import { relative, num, shortDate } from '../../lib/format.js';
import { Button, Tabs, Badge, StatusBadge, Agent, Empty, Skeleton, ErrorNotice, Field, useToast, ConfirmButton, When } from '../../ui/index.jsx';
import { openPanel, openComposer } from '../../shell/ui-state.js';
import { usePrefs, setPrefs } from '../../shell/prefs.js';
import { TaskBoard } from './TaskBoard.jsx';

const EVENT_TEXT = { workspace_created: 'oluşturuldu', workspace_updated: 'güncellendi', workspace_archived: 'arşivlendi', workspace_restored: 'geri alındı' };

export function ProjectDetail({ id }) {
  const location = useLocation();
  const tab = location.search.get('sekme') || 'overview';
  const prefs = usePrefs();
  const { data, loading, error, reload } = useQuery(`v2/projects/${id}`, `/api/v2/projects/${encodeURIComponent(id)}`);
  const { data: workspace } = useQuery('v2/workspace', '/api/v2/workspace');
  if (loading) return <div className="page"><Skeleton rows={6} /></div>;
  if (error) return <div className="page"><ErrorNotice error={error} onRetry={reload} /></div>;
  if (!data) return null;
  const project = data.project;
  const tasks = (workspace?.tasks || data.tasks).filter((t) => t.project_id === id);
  const pinned = prefs.pinnedProjects.includes(id);
  const open = tasks.filter((t) => t.status !== 'done' && !t.archived).length;
  return (
    <div className={`page ${tab === 'tasks' ? 'full' : ''}`}>
      <header className="page-head">
        <div className="crumbs"><Link to="/projeler">Projeler</Link></div>
        <div className="row">
          <h1>{project.title}</h1>
          <div className="actions">
            <Button icon={pinned ? PinOff : Pin} onClick={() => setPrefs((p) => ({ pinnedProjects: pinned ? p.pinnedProjects.filter((x) => x !== id) : [...p.pinnedProjects, id] }))}>{pinned ? 'Sabitlemeyi kaldır' : 'Kenar çubuğuna sabitle'}</Button>
            <Button variant="primary" icon={Plus} onClick={() => openComposer('task', { project_id: id })}>İş ekle</Button>
          </div>
        </div>
        <div className="project-facts">
          <Badge tone={{ active: 'ok', planned: 'info', paused: 'warn', completed: 'stamp' }[project.state]}>{PROJECT_STATE[project.state] || 'Belirtilmedi'}</Badge>
          <span><b className="tnum">{open}</b> açık iş</span>
          <span><b className="tnum">{data.notes.length}</b> kayıt</span>
          <span><b className="tnum">{data.conversations.length}</b> konuşma</span>
          <When value={project.updatedAt} prefix="güncellendi " />
          {project.filled_by && <Badge tone="stamp" title="Kartı Kâhya konuşmalardan ve klasörden güncel tutar; değiştirdiğin alanlara dokunmaz">Kâhya güncel tutuyor</Badge>}
        </div>
        {project.folder && <span className="mono muted" style={{ overflowWrap: 'anywhere' }}>{project.folder}</span>}
      </header>
      <Tabs value={tab} onChange={(v) => setParams({ sekme: v === 'overview' ? null : v })} label="Proje bölümleri" items={[
        { value: 'overview', label: 'Özet' },
        { value: 'tasks', label: 'İşler', count: open },
        { value: 'records', label: 'Kararlar ve kayıtlar', count: data.notes.length },
        { value: 'conversations', label: 'Konuşmalar', count: data.conversations.length },
        { value: 'history', label: 'Geçmiş', count: data.event_count },
      ]} />
      {tab === 'overview' && <Overview project={project} notes={data.notes} tasks={tasks} conversations={data.conversations} />}
      {tab === 'tasks' && <TaskBoard tasks={tasks} projectId={id} showProject={false} />}
      {tab === 'records' && <ProjectRecords notes={data.notes} project={project} />}
      {tab === 'conversations' && <ProjectConversations items={data.conversations} />}
      {tab === 'history' && <ProjectHistory events={data.events} />}
    </div>
  );
}

function Overview({ project, notes, tasks, conversations }) {
  const toast = useToast();
  const [form, setForm] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    setForm({ purpose: project.purpose || '', next_step: project.next_step || '', blocker: project.blocker || '', state: project.state || 'unknown', body: project.body || '' });
  }, [project.revision]); // eslint-disable-line
  if (!form) return null;
  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }));
  const dirty = ['purpose', 'next_step', 'blocker', 'state', 'body'].some((k) => (form[k] || '') !== (project[k] || ''));
  async function save(event) {
    event?.preventDefault();
    setBusy(true);
    try {
      const { body, ...properties } = form;
      await patch(`/api/v2/projects/${project.id}`, { body, properties, expectedRevision: project.revision });
      invalidate('');
      toast('Proje güncellendi');
    } catch (error) { toast(error.message, { tone: 'error' }); } finally { setBusy(false); }
  }
  async function archive() {
    try {
      await del(`/api/v2/projects/${project.id}`, { query: { expectedRevision: project.revision } });
      invalidate('');
      navigate('/projeler');
      toast('Proje arşivlendi');
    } catch (error) { toast(error.message, { tone: 'error' }); }
  }
  const decisions = notes.filter((n) => n.status === 'Geçerli').slice(0, 6);
  const nextTasks = tasks.filter((t) => t.status !== 'done' && !t.archived).slice(0, 5);
  return (
    <div className="grid-2 project-overview">
      <form className="panel panel-pad section" onSubmit={save}>
        <div className="section-head"><span className="label">Proje kartı</span></div>
        <Field label="Amaç"><textarea className="textarea" id="project-purpose" rows={3} value={form.purpose} onChange={set('purpose')} placeholder="Bu proje neden var?" /></Field>
        <div className="form-grid">
          <Field label="Durum"><select className="select" id="project-state" value={form.state} onChange={set('state')}>{Object.entries(PROJECT_STATE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
          <Field label="Sıradaki adım"><input className="input" id="project-next" value={form.next_step} onChange={set('next_step')} /></Field>
        </div>
        <Field label="Engel" hint="Ajanlar bu projeyle çalışırken açık işleri ve engeli bağlam olarak görür."><input className="input" id="project-blocker" value={form.blocker} onChange={set('blocker')} /></Field>
        <Field label="Notlar"><textarea className="textarea" id="project-body" rows={4} value={form.body} onChange={set('body')} /></Field>
        <div className="form-actions" style={{ justifyContent: 'space-between' }}>
          <ConfirmButton size="sm" icon={Archive} confirmLabel="Projeyi arşivle?" onConfirm={archive}>Arşivle</ConfirmButton>
          <Button variant="primary" type="submit" icon={Save} busy={busy} disabled={!dirty}>Kaydet</Button>
        </div>
      </form>
      <div style={{ display: 'grid', gap: 20, alignContent: 'start' }}>
        <section className="section">
          <div className="section-head"><h2>Sıradaki işler</h2><span className="spacer" /><Link className="link" to={`/projeler/${project.id}?sekme=tasks`} style={{ fontSize: 12 }}>Pano</Link></div>
          <div className="panel list">
            {nextTasks.length ? nextTasks.map((t) => (
              <button key={t.id} type="button" className="item" style={{ gridTemplateColumns: 'minmax(0,1fr) auto' }} onClick={() => openPanel('task', t.id)}>
                <span className="item-main"><span className="item-title">{t.title}</span><span className="item-sub">{t.due_date ? shortDate(t.due_date) : 'Tarihsiz'}</span></span>
                <Badge tone={t.status === 'blocked' ? 'risk' : t.status === 'doing' ? 'info' : ''}>{{ todo: 'Yapılacak', doing: 'Sürüyor', blocked: 'Engelli' }[t.status]}</Badge>
              </button>
            )) : <Empty title="Açık iş yok">Pano sekmesinden iş ekleyebilirsin.</Empty>}
          </div>
        </section>
        <section className="section">
          <div className="section-head"><h2>Geçerli kararlar</h2></div>
          <div className="panel list">
            {decisions.length ? decisions.map((n) => (
              <button key={n.id} type="button" className="item" style={{ gridTemplateColumns: 'minmax(0,1fr) auto' }} onClick={() => openPanel('record', n.id)}>
                <span className="item-main"><span className="item-title">{n.title}</span><span className="item-sub clamp-2">{n.body}</span></span>
                <Badge tone="outline">{kindLabel(n.kind)}</Badge>
              </button>
            )) : <Empty title="Bu projeye ait onaylı karar yok" />}
          </div>
        </section>
        {conversations[0] && (
          <section className="section">
            <div className="section-head"><h2>Son konuşma</h2></div>
            <Link to={`/arsiv/konusma/${conversations[0].hash}`} className="panel item" style={{ gridTemplateColumns: 'minmax(0,1fr) auto' }}>
              <span className="item-main"><span className="item-title">{conversations[0].title}</span><span className="item-sub"><Agent name={conversations[0].agent} /> · {num(conversations[0].turn_count)} mesaj</span></span>
              <span className="item-meta">{relative(conversations[0].updated)}</span>
            </Link>
          </section>
        )}
      </div>
    </div>
  );
}

function ProjectRecords({ notes, project }) {
  if (!notes.length) return <Empty center icon={FileText} title="Bu projeye ait kayıt yok" action={<Button icon={Plus} onClick={() => openComposer('record', { project: project.title })}>Kayıt ekle</Button>} />;
  const groups = [['Geçerli', notes.filter((n) => n.status === 'Geçerli')], ['İncelemede', notes.filter((n) => n.status === 'İncelemede')], ['Taslak', notes.filter((n) => n.status === 'Taslak')]];
  return (
    <div style={{ display: 'grid', gap: 20 }}>
      {groups.filter(([, items]) => items.length).map(([label, items]) => (
        <section key={label} className="section">
          <div className="section-head"><h2>{label}</h2><span className="count">{items.length}</span></div>
          <div className="panel list">
            {items.map((n) => (
              <button key={n.id} type="button" className="item" style={{ gridTemplateColumns: 'minmax(0,1fr) auto' }} onClick={() => openPanel('record', n.id)}>
                <span className="item-main"><span className="item-title">{n.title}</span><span className="item-sub clamp-2">{n.body}</span></span>
                <span className="item-meta"><Badge tone="outline">{kindLabel(n.kind)}</Badge><When value={n.updatedAt} /></span>
              </button>
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}

function ProjectConversations({ items }) {
  if (!items.length) return <Empty center icon={MessageSquare} title="Bu projeyle eşleşen konuşma yok">Konuşmalar çalışma klasörüne veya başlığına göre projeye bağlanır.</Empty>;
  return (
    <div className="panel list">
      {items.map((c) => (
        <Link key={c.hash} to={`/arsiv/konusma/${c.hash}`} className="item" style={{ gridTemplateColumns: 'minmax(0,1fr) auto' }}>
          <span className="item-main"><span className="item-title">{c.title}</span><span className="item-sub"><Agent name={c.agent} /> · {num(c.turn_count || 0)} mesaj</span></span>
          <span className="item-meta">{relative(c.updated || c.created)}</span>
        </Link>
      ))}
    </div>
  );
}

function ProjectHistory({ events }) {
  if (!events.length) return <Empty center icon={History} title="Henüz geçmiş yok">Proje ve işlerindeki değişiklikler burada sırayla görünür.</Empty>;
  return (
    <ol className="timeline panel panel-pad">
      {events.map((e) => (
        <li key={e.id}><span><b>{e.details.title}</b> {e.details.entity_type === 'task' ? 'işi' : e.details.entity_type === 'project' ? 'projesi' : 'kaydı'} {EVENT_TEXT[e.type] || e.type}</span><When value={e.at} /></li>
      ))}
    </ol>
  );
}

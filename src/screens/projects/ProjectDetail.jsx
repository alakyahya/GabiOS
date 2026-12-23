import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Pin, PinOff, Plus, Archive, MessageSquare, FileText, History, Save, Ellipsis, Merge, CircleSlash, FolderInput } from 'lucide-react';
import { useQuery } from '../../lib/store.js';
import { address, at, conversationFilters, projectConversations } from '../../lib/data.js';
import { api, patch, post, del } from '../../lib/api.js';
import { Link, useLocation, setParams, navigate } from '../../lib/router.js';
import { PROJECT_STATE, NO_PROJECT, kindLabel } from '../../lib/labels.js';
import { num, plain, relative, shortDate, titleIsText } from '../../lib/format.js';
import { Button, IconButton, Tabs, Badge, Agent, Chip, Empty, Skeleton, ErrorNotice, Field, Popover, useToast, When } from '../../ui/index.jsx';
import { ConversationList, Yours } from '../../ui/conversations.jsx';
import { opens, openComposer } from '../../shell/ui-state.js';
import { usePrefs, setPrefs } from '../../shell/prefs.js';
import { TaskBoard } from './TaskBoard.jsx';
import { ChooseProject, moveConversations } from './ChooseProject.jsx';

const EVENT_TEXT = { workspace_created: 'oluşturuldu', workspace_updated: 'güncellendi', workspace_archived: 'arşivlendi', workspace_restored: 'geri alındı' };

export function ProjectDetail({ id }) {
  const location = useLocation();
  const tab = location.search.get('sekme') || 'overview';
  const prefs = usePrefs();
  const { data, loading, error, reload } = useQuery(at.project(id), { keepPrevious: false });
  const { data: workspace } = useQuery(at.workspace);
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
            <Button icon={pinned ? PinOff : Pin} onClick={() => setPrefs((p) => ({ pinnedProjects: pinned ? p.pinnedProjects.filter((x) => x !== id) : [...p.pinnedProjects, id] }))}>{pinned ? 'Sabitlemeyi kaldır' : 'Sabitle'}</Button>
            <Button variant="primary" icon={Plus} onClick={() => openComposer('task', { project_id: id })}>İş ekle</Button>
            <More project={project} />
          </div>
        </div>
        <div className="project-facts">
          {project.state && project.state !== 'unknown' && <Badge tone={{ active: 'ok', planned: 'info', paused: 'warn', completed: 'stamp' }[project.state]}>{PROJECT_STATE[project.state]}</Badge>}
          <span><b className="tnum">{open}</b> açık iş</span>
          <span><b className="tnum">{num(data.notes.length)}</b> kayıt</span>
          <span><b className="tnum">{num(data.conversation_count)}</b> konuşma</span>
          {data.last_conversation && <When value={data.last_conversation.last_at} prefix="son konuşma " />}
          {project.filled_by && <Badge title="Kartı Kâhya konuşmalardan güncel tutar; senin yazdığın alanlara dokunmaz">Kâhya güncel tutuyor</Badge>}
          {project.dismissed && <Badge tone="warn">{NO_PROJECT[project.dismissed]}</Badge>}
          {project.archived && !project.dismissed && <Badge>Arşivde</Badge>}
        </div>
        {data.folders.length > 0 && <span className="mono muted" style={{ overflowWrap: 'anywhere' }} title="Bu projenin konuşmaları bu klasörlerde geçiyor">{data.folders.join(' · ')}</span>}
      </header>
      <Tabs value={tab} onChange={(v) => setParams({ sekme: v === 'overview' ? null : v })} label="Proje bölümleri" items={[
        { value: 'overview', label: 'Özet' },
        { value: 'tasks', label: 'İşler', count: open },
        { value: 'records', label: 'Kararlar ve kayıtlar', count: data.notes.length },
        { value: 'conversations', label: 'Konuşmalar', count: data.conversation_count },
        { value: 'history', label: 'Geçmiş', count: data.event_count },
      ]} />
      {tab === 'overview' && <Overview project={project} notes={data.notes} tasks={tasks} last={data.last_conversation} />}
      {tab === 'tasks' && <TaskBoard tasks={tasks} projectId={id} showProject={false} />}
      {tab === 'records' && <ProjectRecords notes={data.notes} project={project} />}
      {tab === 'conversations' && <ProjectConversations project={project} total={data.conversation_count} />}
      {tab === 'history' && <ProjectHistory events={data.events} />}
    </div>
  );
}

/** What is done to a project as a whole. All of it can be taken back, so nothing asks twice. */
function More({ project }) {
  const toast = useToast();
  const button = useRef(null);
  const [open, setOpen] = useState('');
  const close = useCallback(() => setOpen(''), []);
  /** Leave the page, and offer the way back for a while. */
  async function change(work, to, text, undo) {
    close();
    try {
      const result = await work();
      navigate(to);
      toast(text, { timeout: 9000, action: { label: 'Geri al', run: async () => {
        try { await undo(result); navigate(`/projeler/${project.id}`); } catch (error) { toast(error.message, { tone: 'error' }); }
      } } });
    } catch (error) { toast(error.message, { tone: 'error' }); }
  }
  const takeBack = ({ action }) => post(`/api/steward/actions/${action}/undo`);
  const merge = ({ project: into }) => change(() => post(`${at.projectStats}/${project.id}/merge`, { into: into.id }), `/projeler/${into.id}`, `“${project.title}” artık “${into.title}” projesinde`, takeBack);
  const dismiss = () => change(() => post(`${at.projectStats}/${project.id}/dismiss`), '/projeler', `“${project.title}” artık proje sayılmıyor`, takeBack);
  const archive = () => change(() => del(address(at.project(project.id), { expectedRevision: project.revision })), '/projeler', 'Proje arşivlendi',
    ({ revision }) => patch(at.project(project.id), { archived: false, expectedRevision: revision }));
  const restore = () => patch(at.project(project.id), { archived: false, expectedRevision: project.revision }).then(() => toast('Proje listeye geri geldi'), (error) => toast(error.message, { tone: 'error' }));
  if (project.archived) return <Button onClick={restore}>Listeye geri al</Button>;
  return (
    <>
      <span ref={button}><IconButton icon={Ellipsis} label="Diğer işlemler" aria-haspopup="menu" aria-expanded={Boolean(open)} onClick={() => setOpen((o) => (o ? '' : 'menu'))} /></span>
      <Popover anchor={button.current} open={open === 'menu'} onClose={close} align="end">
        <button type="button" className="menu-item" role="menuitem" onClick={() => setOpen('merge')}><Merge aria-hidden="true" />Başka projeyle birleştir</button>
        <button type="button" className="menu-item" role="menuitem" onClick={archive}><Archive aria-hidden="true" />Arşivle</button>
        <button type="button" className="menu-item" role="menuitem" onClick={dismiss}><CircleSlash aria-hidden="true" />Bu bir proje değil</button>
      </Popover>
      <ChooseProject anchor={button.current} open={open === 'merge'} onClose={close} align="end" onPick={merge} without={project.id}
        note={`“${project.title}” hangi projenin parçası? Konuşmaları, kayıtları ve işleri ona geçer.`} />
    </>
  );
}

const list = (text) => text.split(',').map((name) => name.trim()).filter(Boolean);
const cardOf = (project) => ({ title: project.title, purpose: project.purpose || '', next_step: project.next_step || '', blocker: project.blocker || '', state: project.state || 'unknown',
  aliases: (project.aliases || []).join(', '), body: project.body || '' });

function Overview({ project, notes, tasks, last }) {
  const toast = useToast();
  const [form, setForm] = useState(() => cardOf(project));
  const [busy, setBusy] = useState(false);
  useEffect(() => { setForm(cardOf(project)); }, [project.revision]); // eslint-disable-line
  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }));
  const saved = cardOf(project);
  const dirty = Object.keys(saved).some((key) => form[key] !== saved[key]);
  async function save(event) {
    event?.preventDefault();
    setBusy(true);
    try {
      const { title, body, aliases, ...properties } = form;
      await patch(at.project(project.id), { title, body, properties: { ...properties, aliases: list(aliases) }, expectedRevision: project.revision });
      toast('Proje güncellendi');
    } catch (error) { toast(error.message, { tone: 'error' }); } finally { setBusy(false); }
  }
  const decisions = notes.filter((n) => n.status === 'Geçerli').slice(0, 6);
  const nextTasks = tasks.filter((t) => t.status !== 'done' && !t.archived).slice(0, 5);
  return (
    <div className="grid-2 project-overview">
      <form className="panel panel-pad section" onSubmit={save}>
        <div className="section-head"><span className="label">Proje kartı</span></div>
        <Field label="Ad"><input className="input" id="project-title" value={form.title} onChange={set('title')} required maxLength={120} /></Field>
        <Field label="Amaç"><textarea className="textarea" id="project-purpose" rows={3} value={form.purpose} onChange={set('purpose')} placeholder="Bu proje neden var?" /></Field>
        <div className="form-grid">
          <Field label="Durum"><select className="select" id="project-state" value={form.state} onChange={set('state')}>{Object.entries(PROJECT_STATE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
          <Field label="Sıradaki adım"><input className="input" id="project-next" value={form.next_step} onChange={set('next_step')} /></Field>
        </div>
        <Field label="Engel" hint="Ajanlar bu projeyle çalışırken açık işleri ve engeli bağlam olarak görür."><input className="input" id="project-blocker" value={form.blocker} onChange={set('blocker')} /></Field>
        <Field label="Diğer adları" hint="Eski adları ve kısaltmaları, virgülle ayır. Konuşmalarda bunlardan biri geçince de bu proje anlaşılır."><input className="input" id="project-aliases" value={form.aliases} onChange={set('aliases')} /></Field>
        <Field label="Notlar"><textarea className="textarea" id="project-body" rows={4} value={form.body} onChange={set('body')} /></Field>
        <div className="form-actions"><Button variant="primary" type="submit" icon={Save} busy={busy} disabled={!dirty || !form.title.trim()}>Kaydet</Button></div>
      </form>
      <div style={{ display: 'grid', gap: 20, alignContent: 'start' }}>
        <section className="section">
          <div className="section-head"><h2>Sıradaki işler</h2><span className="spacer" /><Link className="link" to={`/projeler/${project.id}?sekme=tasks`}>Pano</Link></div>
          <div className="panel list">
            {nextTasks.length ? nextTasks.map((t) => (
              <button key={t.id} type="button" className="item" style={{ gridTemplateColumns: 'minmax(0,1fr) auto' }} {...opens('task', t.id)}>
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
              <button key={n.id} type="button" className="item" style={{ gridTemplateColumns: 'minmax(0,1fr) auto' }} {...opens('record', n.id)}>
                <RecordText record={n} />
                <Badge tone="outline">{kindLabel(n.kind)}</Badge>
              </button>
            )) : <Empty title="Bu projeye ait onaylı karar yok" />}
          </div>
        </section>
        {last && (
          <section className="section">
            <div className="section-head"><h2>Son konuşma</h2></div>
            <Link to={`/arsiv/konusma/${last.hash}`} className="panel item" style={{ gridTemplateColumns: 'minmax(0,1fr) auto' }}>
              <span className="item-main"><span className="item-title">{last.title}</span><span className="item-sub"><Agent name={last.agent} /> · {num(last.turn_count)} mesaj</span></span>
              <span className="item-meta">{relative(last.last_at)}</span>
            </Link>
          </section>
        )}
      </div>
    </div>
  );
}

function RecordText({ record }) {
  if (titleIsText(record.title, record.body)) return <span className="item-main"><span className="item-title clamp-2">{plain(record.body)}</span></span>;
  return <span className="item-main"><span className="item-title">{plain(record.title)}</span><span className="item-sub clamp-2">{plain(record.body)}</span></span>;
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
              <button key={n.id} type="button" className="item" style={{ gridTemplateColumns: 'minmax(0,1fr) auto' }} {...opens('record', n.id)}>
                <RecordText record={n} />
                <span className="item-meta"><Badge tone="outline">{kindLabel(n.kind)}</Badge><When value={n.updatedAt} /></span>
              </button>
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}

function ProjectConversations({ project, total }) {
  const toast = useToast();
  const { search } = useLocation();
  const { yours } = conversationFilters(search);
  const [limit, setLimit] = useState(40);
  const query = projectConversations(project.id, search, limit);
  const { data, loading, error, reload } = useQuery(at.conversations(query));
  const [moving, setMoving] = useState(null);
  const close = useCallback(() => setMoving(null), []);
  if (!total) return <Empty center icon={MessageSquare} title="Bu projeye bağlı konuşma yok">Bir konuşma ne hakkındaysa o projeye kendiliğinden bağlanır. İstersen konuşmayı açıp projesini kendin de seçebilirsin.</Empty>;
  const one = moving?.conversation;
  const all = async () => [one, ...(one.repeats ? (await api(at.alike(query, one.hash))).items : [])].map((c) => c.hash);
  return (
    <div style={{ display: 'grid', gap: 16 }}>
      <div className="chips">
        <Chip pressed={!yours} count={total} onClick={() => setParams({ benim: null })}>Hepsi</Chip>
        <Yours pressed={yours} count={data?.yours} onChange={(on) => setParams({ benim: on ? 1 : null })} />
      </div>
      <ErrorNotice error={error} onRetry={reload} />
      {loading ? <Skeleton rows={8} /> : data?.items.length ? <ConversationList items={data.items} query={query} project={project.title} action={(c) => (
        <IconButton icon={FolderInput} label="Projesini değiştir" onClick={(e) => setMoving({ conversation: c, anchor: e.currentTarget })} />
      )} /> : data && <Empty center icon={MessageSquare} title="Bu projede senin yazdığın konuşma yok">Buradaki konuşmaların hepsini betikler ve ajanlar açmış.</Empty>}
      {data?.total > data?.items.length && <div><Button onClick={() => setLimit((l) => l * 2 + 20)}>Daha eskiler</Button></div>}
      <ChooseProject anchor={moving?.anchor} open={Boolean(moving)} onClose={close} align="end" current={project.title} none fresh
        note={one?.repeats ? `Aynı türden bu ${num(one.repeats + 1)} konuşma hangi projenin?` : 'Bu konuşma hangi projenin?'}
        onPick={(choice) => { close(); moveConversations(all, choice, toast); }} />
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

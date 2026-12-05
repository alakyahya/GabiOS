import React, { useMemo, useState } from 'react';
import { Plus, CalendarDays, AlertOctagon } from 'lucide-react';
import { useQuery, invalidate, setQueryData } from '../../lib/store.js';
import { patch, post } from '../../lib/api.js';
import { useLocation, setParams } from '../../lib/router.js';
import { TASK_STATUS, TASK_ORDER, PRIORITY } from '../../lib/labels.js';
import { dayKey, shortDate } from '../../lib/format.js';
import { Button, Empty, useToast, Segmented, Skeleton } from '../../ui/index.jsx';
import { openPanel, openComposer } from '../../shell/ui-state.js';

/** Kanban of tasks. Drag between columns or use the card's status menu (keyboard). */
export function TaskBoard({ tasks, projectId, showProject = true }) {
  const toast = useToast();
  const [dragging, setDragging] = useState(null);
  const [over, setOver] = useState(null);
  const columns = useMemo(() => {
    const result = Object.fromEntries(TASK_ORDER.map((s) => [s, []]));
    for (const task of tasks) if (!task.archived) (result[task.status] || result.todo).push(task);
    for (const list of Object.values(result)) list.sort((a, b) => ({ high: 0, normal: 1, low: 2 }[a.priority] - { high: 0, normal: 1, low: 2 }[b.priority]) || (a.due_date || '9999').localeCompare(b.due_date || '9999'));
    return result;
  }, [tasks]);

  async function move(task, status) {
    if (task.status === status) return;
    // Optimistic: the card moves immediately; a conflict reloads the board.
    setQueryData('v2/workspace', (data) => data && { ...data, tasks: data.tasks.map((t) => (t.id === task.id ? { ...t, status } : t)) });
    try {
      await patch(`/api/v2/tasks/${task.id}`, { properties: { status }, expectedRevision: task.revision });
      invalidate('');
    } catch (error) {
      toast(error.message, { tone: 'error' });
      invalidate('');
    }
  }
  async function quickAdd(status, title) {
    try {
      await post('/api/v2/tasks', { title, properties: { status, project_id: projectId || '' } });
      invalidate('');
    } catch (error) { toast(error.message, { tone: 'error' }); }
  }
  const today = dayKey();
  return (
    <div className="board">
      {TASK_ORDER.map((status) => (
        <section key={status} className="board-col" data-over={over === status}
          onDragOver={(e) => { e.preventDefault(); setOver(status); }}
          onDragLeave={() => setOver((o) => (o === status ? null : o))}
          onDrop={(e) => { e.preventDefault(); setOver(null); if (dragging) move(dragging, status); setDragging(null); }}
          aria-label={TASK_STATUS[status].label}>
          <header className="board-head">
            <span className={`dot tone-${TASK_STATUS[status].tone}`} aria-hidden="true" />
            <h3>{TASK_STATUS[status].label}</h3>
            <span className="count">{columns[status].length}</span>
          </header>
          <div className="board-cards">
            {columns[status].map((task) => (
              <article key={task.id} className="card" draggable onDragStart={() => setDragging(task)} onDragEnd={() => setDragging(null)} data-dragging={dragging?.id === task.id}>
                <button type="button" className="card-title" onClick={() => openPanel('task', task.id)}>{task.title}</button>
                <div className="card-meta">
                  {showProject && task.project && task.project !== 'Kişisel' && <span>{task.project}</span>}
                  {task.due_date && <span className={task.due_date < today && status !== 'done' ? 'late' : ''}><CalendarDays size={11} /> {shortDate(task.due_date)}</span>}
                  {task.priority === 'high' && <span className="hi">{PRIORITY.high}</span>}
                  {status === 'blocked' && task.blocker && <span className="late"><AlertOctagon size={11} /> {task.blocker.slice(0, 40)}</span>}
                </div>
                <select className="card-move" aria-label={`${task.title} durumunu değiştir`} value={status} onChange={(e) => move(task, e.target.value)}>
                  {TASK_ORDER.map((s) => <option key={s} value={s}>{TASK_STATUS[s].label}</option>)}
                </select>
              </article>
            ))}
            <QuickAdd onAdd={(title) => quickAdd(status, title)} />
          </div>
        </section>
      ))}
    </div>
  );
}

function QuickAdd({ onAdd }) {
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState('');
  if (!open) return <button type="button" className="board-add" onClick={() => setOpen(true)}><Plus size={14} /> İş ekle</button>;
  return (
    <form className="board-form" onSubmit={(e) => { e.preventDefault(); if (title.trim()) onAdd(title.trim()); setTitle(''); }}>
      <input className="input" autoFocus value={title} onChange={(e) => setTitle(e.target.value)} onBlur={() => !title && setOpen(false)}
        onKeyDown={(e) => { if (e.key === 'Escape') setOpen(false); }} placeholder="İşin adı, Enter ile ekle" aria-label="Yeni iş" />
    </form>
  );
}

export function TaskBoardPage() {
  const location = useLocation();
  const project = location.search.get('proje') || '';
  const { data, loading } = useQuery('v2/workspace', '/api/v2/workspace');
  const tasks = (data?.tasks || []).filter((t) => !project || t.project_id === project);
  const projects = data?.projects || [];
  return (
    <div className="page full">
      <header className="page-head">
        <div className="crumbs"><a href="/projeler" onClick={(e) => { e.preventDefault(); history.back(); }}>Projeler</a></div>
        <div className="row">
          <h1>Tüm işler</h1>
          <div className="actions">
            <select className="select" style={{ width: 200 }} aria-label="Projeye göre süz" value={project} onChange={(e) => setParams({ proje: e.target.value })}>
              <option value="">Bütün projeler</option>
              {projects.map((p) => <option key={p.id} value={p.id}>{p.title}</option>)}
            </select>
            <Button variant="primary" icon={Plus} onClick={() => openComposer('task', { project_id: project })}>Yeni iş</Button>
          </div>
        </div>
      </header>
      {loading ? <Skeleton rows={5} /> : <TaskBoard tasks={tasks} projectId={project} />}
    </div>
  );
}

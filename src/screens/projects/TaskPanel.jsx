import React, { useEffect, useState } from 'react';
import { Archive, RotateCcw } from 'lucide-react';
import { patch, del } from '../../lib/api.js';
import { useQuery, invalidate } from '../../lib/store.js';
import { Link } from '../../lib/router.js';
import { TASK_STATUS, PRIORITY } from '../../lib/labels.js';
import { fullDate } from '../../lib/format.js';
import { Field, Button, Skeleton, ErrorNotice, Badge, When, useToast, ConfirmButton } from '../../ui/index.jsx';
import { closePanel } from '../../shell/ui-state.js';

export function TaskPanel({ id }) {
  const toast = useToast();
  const { data: task, error, loading, reload } = useQuery(`v2/tasks/${id}`, `/api/v2/tasks/${encodeURIComponent(id)}`);
  const { data: projects } = useQuery('v2/projects', '/api/v2/projects');
  const [form, setForm] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (task) setForm({ title: task.title, body: task.body || '', status: task.status, priority: task.priority, due_date: task.due_date || '', project_id: task.project_id || '', blocker: task.blocker || '' });
  }, [task?.revision]); // eslint-disable-line
  if (loading || !form) return error ? <ErrorNotice error={error} onRetry={reload} /> : <Skeleton rows={4} />;
  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }));
  const dirty = Object.keys(form).some((k) => (form[k] || '') !== (task[k] || ''));

  async function save(changes = form) {
    setBusy(true);
    try {
      const { title, body, ...props } = changes;
      await patch(`/api/v2/tasks/${encodeURIComponent(id)}`, { title, body, properties: props, expectedRevision: task.revision });
      invalidate('');
      toast('İş güncellendi');
    } catch (error) { toast(error.message, { tone: 'error' }); } finally { setBusy(false); }
  }
  async function archive(value) {
    try {
      if (value) await del(`/api/v2/tasks/${encodeURIComponent(id)}`, { query: { expectedRevision: task.revision } });
      else await patch(`/api/v2/tasks/${encodeURIComponent(id)}`, { archived: false, expectedRevision: task.revision });
      invalidate('');
      toast(value ? 'İş arşivlendi' : 'İş geri alındı');
      if (value) closePanel();
    } catch (error) { toast(error.message, { tone: 'error' }); }
  }
  const project = (projects?.items || []).find((p) => p.id === form.project_id);
  return (
    <form onSubmit={(e) => { e.preventDefault(); save(); }} style={{ display: 'grid', gap: 16 }}>
      <div style={{ display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap' }}>
        <Badge tone={TASK_STATUS[task.status]?.tone} dot>{TASK_STATUS[task.status]?.label}</Badge>
        {task.priority === 'high' && <Badge tone="risk">Yüksek öncelik</Badge>}
        {task.archived && <Badge tone="outline">Arşivde</Badge>}
        {project && <Link className="link" to={`/projeler/${project.id}`} style={{ fontSize: 12 }}>{project.title}</Link>}
      </div>
      <Field label="Başlık"><input className="input" id="task-title" value={form.title} onChange={set('title')} required /></Field>
      <div className="segmented" role="group" aria-label="Durum" style={{ width: 'fit-content', flexWrap: 'wrap' }}>
        {Object.entries(TASK_STATUS).map(([key, value]) => (
          <button key={key} type="button" aria-pressed={form.status === key} onClick={() => { const next = { ...form, status: key }; setForm(next); save(next); }}>{value.label}</button>
        ))}
      </div>
      <div className="form-grid">
        <Field label="Proje">
          <select className="select" id="task-project" value={form.project_id} onChange={set('project_id')}>
            <option value="">Projesiz</option>
            {(projects?.items || []).map((p) => <option key={p.id} value={p.id}>{p.title}</option>)}
          </select>
        </Field>
        <Field label="Öncelik"><select className="select" id="task-priority" value={form.priority} onChange={set('priority')}>{Object.entries(PRIORITY).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
        <Field label="Tarih"><input type="date" className="input" id="task-due" value={form.due_date} onChange={set('due_date')} /></Field>
      </div>
      {form.status === 'blocked' && <Field label="Ne engelliyor?"><input className="input" id="task-blocker" value={form.blocker} onChange={set('blocker')} /></Field>}
      <Field label="Not"><textarea className="textarea" id="task-body" value={form.body} onChange={set('body')} rows={5} /></Field>
      <div className="form-actions" style={{ justifyContent: 'space-between' }}>
        {task.archived
          ? <Button size="sm" icon={RotateCcw} onClick={() => archive(false)}>Arşivden çıkar</Button>
          : <ConfirmButton size="sm" icon={Archive} confirmLabel="Arşivle?" onConfirm={() => archive(true)}>Arşivle</ConfirmButton>}
        <Button variant="primary" type="submit" busy={busy} disabled={!dirty}>Değişiklikleri kaydet</Button>
      </div>
      <p className="muted" style={{ fontSize: 12 }}>Oluşturuldu {fullDate(task.createdAt)} · <When value={task.updatedAt} prefix="son değişiklik " /></p>
    </form>
  );
}

import React, { useState } from 'react';
import { post } from '../lib/api.js';
import { invalidate, useQuery } from '../lib/store.js';
import { dayKey } from '../lib/format.js';
import { KIND_OPTIONS, PRIORITY, TASK_STATUS, PROJECT_STATE, MOODS } from '../lib/labels.js';
import { Dialog, Field, Button, ErrorNotice, Chip, useToast } from '../ui/index.jsx';
import { closeComposer, openPanel } from './ui-state.js';
import { navigate } from '../lib/router.js';

const TITLES = { record: 'Yeni hafıza kaydı', task: 'Yeni iş', project: 'Yeni proje', person: 'Yeni kişi', journal: 'Günlük notu' };

export function Composer({ type, preset }) {
  const toast = useToast();
  const { data: projects } = useQuery('v2/projects', '/api/v2/projects');
  const { data: overview } = useQuery('v3/overview', '/api/v3/overview');
  const [form, setForm] = useState({
    title: '', body: '', kind: 'Not', status: 'Taslak', project: 'Genel', tags: '',
    project_id: '', priority: 'normal', task_status: 'todo', due_date: '',
    purpose: '', state: 'active', next_step: '', relationship: '', contact: '',
    day: dayKey(), mood: '', ...preset,
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const set = (key) => (event) => setForm((f) => ({ ...f, [key]: event.target ? event.target.value : event }));
  const projectNames = [...new Set(['Genel', ...(overview?.projects || []), ...((projects?.items || []).map((p) => p.title))])];

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      let created;
      if (type === 'record') {
        created = await post('/api/notes', {
          title: form.title.trim(), body: form.body.trim() || form.title.trim(), kind: form.kind, status: form.status,
          project: form.project || 'Genel', tags: form.tags.split(',').map((t) => t.trim()).filter(Boolean),
        });
        openPanel('record', created.id);
      } else if (type === 'task') {
        created = await post('/api/v2/tasks', { title: form.title.trim(), body: form.body, properties: {
          project_id: form.project_id, status: form.task_status, priority: form.priority, due_date: form.due_date } });
        openPanel('task', created.id);
      } else if (type === 'project') {
        created = await post('/api/v2/projects', { title: form.title.trim(), body: form.body, properties: {
          purpose: form.purpose, state: form.state, next_step: form.next_step } });
        navigate(`/projeler/${created.id}`);
      } else if (type === 'person') {
        created = await post('/api/v2/people', { title: form.title.trim(), body: form.body, properties: {
          relationship: form.relationship, contact: form.contact } });
        openPanel('person', created.id);
      } else if (type === 'journal') {
        created = await post('/api/v2/journal', { title: form.title.trim() || `Günlük · ${form.day}`, body: form.body, properties: {
          day: form.day, mood: form.mood } });
      }
      invalidate('');
      toast(type === 'journal' ? 'Günlüğe eklendi' : 'Kaydedildi');
      closeComposer();
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  const titleLabel = { record: 'Başlık', task: 'Ne yapılacak?', project: 'Proje adı', person: 'Ad', journal: 'Başlık (isteğe bağlı)' }[type];
  return (
    <Dialog open onClose={closeComposer} title={TITLES[type]}>
      <form onSubmit={submit} style={{ display: 'contents' }}>
        <div className="dialog-body">
          <Field label={titleLabel}>
            <input className="input" id="composer-title" autoFocus value={form.title} onChange={set('title')} required={type !== 'journal'} maxLength={180} />
          </Field>
          {type === 'record' && (
            <>
              <Field label="İçerik" hint="Ajanlar bu metni bağlam olarak okur. Kısa, tek bir karar ya da tercih yaz.">
                <textarea className="textarea" id="composer-body" value={form.body} onChange={set('body')} rows={6} />
              </Field>
              <div className="form-grid">
                <Field label="Tür">
                  <select className="select" id="composer-kind" value={form.kind} onChange={set('kind')}>{KIND_OPTIONS.map((k) => <option key={k}>{k}</option>)}</select>
                </Field>
                <Field label="Proje">
                  <input className="input" id="composer-project" list="composer-projects" value={form.project} onChange={set('project')} />
                  <datalist id="composer-projects">{projectNames.map((p) => <option key={p} value={p} />)}</datalist>
                </Field>
                <Field label="Durum">
                  <select className="select" id="composer-status" value={form.status} onChange={set('status')}>
                    <option value="Taslak">Taslak</option><option value="Geçerli">Geçerli (ajanlar kullanır)</option><option value="İncelemede">İncelemede</option>
                  </select>
                </Field>
              </div>
              <Field label="Etiketler" hint="Virgülle ayır"><input className="input" id="composer-tags" value={form.tags} onChange={set('tags')} /></Field>
            </>
          )}
          {type === 'task' && (
            <>
              <div className="form-grid">
                <Field label="Proje">
                  <select className="select" id="composer-task-project" value={form.project_id} onChange={set('project_id')}>
                    <option value="">Projesiz</option>
                    {(projects?.items || []).map((p) => <option key={p.id} value={p.id}>{p.title}</option>)}
                  </select>
                </Field>
                <Field label="Durum">
                  <select className="select" id="composer-task-status" value={form.task_status} onChange={set('task_status')}>
                    {Object.entries(TASK_STATUS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
                  </select>
                </Field>
                <Field label="Öncelik">
                  <select className="select" id="composer-priority" value={form.priority} onChange={set('priority')}>
                    {Object.entries(PRIORITY).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </select>
                </Field>
                <Field label="Tarih"><input type="date" className="input" id="composer-due" value={form.due_date} onChange={set('due_date')} /></Field>
              </div>
              <Field label="Not"><textarea className="textarea" id="composer-task-body" value={form.body} onChange={set('body')} rows={3} /></Field>
            </>
          )}
          {type === 'project' && (
            <>
              <Field label="Amaç"><textarea className="textarea" id="composer-purpose" value={form.purpose} onChange={set('purpose')} rows={3} /></Field>
              <div className="form-grid">
                <Field label="Durum">
                  <select className="select" id="composer-state" value={form.state} onChange={set('state')}>
                    {Object.entries(PROJECT_STATE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </select>
                </Field>
                <Field label="Sıradaki adım"><input className="input" id="composer-next" value={form.next_step} onChange={set('next_step')} /></Field>
              </div>
            </>
          )}
          {type === 'person' && (
            <>
              <div className="form-grid">
                <Field label="İlişki"><input className="input" id="composer-relationship" value={form.relationship} onChange={set('relationship')} placeholder="Ekip arkadaşı, müşteri…" /></Field>
                <Field label="İletişim"><input className="input" id="composer-contact" value={form.contact} onChange={set('contact')} /></Field>
              </div>
              <Field label="Not"><textarea className="textarea" id="composer-person-body" value={form.body} onChange={set('body')} rows={3} /></Field>
            </>
          )}
          {type === 'journal' && (
            <>
              <Field label="Gün"><input type="date" className="input" id="composer-day" value={form.day} onChange={set('day')} required /></Field>
              <Field label="Bugün nasıldı?"><textarea className="textarea" id="composer-journal-body" value={form.body} onChange={set('body')} rows={6} /></Field>
              <div className="field"><span>Ruh hâli</span>
                <div className="chips">{MOODS.map((m) => <Chip key={m} pressed={form.mood === m} onClick={() => setForm((f) => ({ ...f, mood: f.mood === m ? '' : m }))}>{m}</Chip>)}</div>
              </div>
            </>
          )}
          <ErrorNotice error={error} />
        </div>
        <div className="dialog-foot">
          <Button variant="quiet" onClick={closeComposer}>Vazgeç</Button>
          <Button variant="primary" type="submit" busy={busy}>Kaydet</Button>
        </div>
      </form>
    </Dialog>
  );
}

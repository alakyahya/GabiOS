import React, { useEffect, useState } from 'react';
import { Archive } from 'lucide-react';
import { patch, del } from '../../lib/api.js';
import { useQuery, invalidate } from '../../lib/store.js';
import { Field, Button, Skeleton, ErrorNotice, useToast, ConfirmButton, When } from '../../ui/index.jsx';
import { closePanel } from '../../shell/ui-state.js';

export function PersonPanel({ id }) {
  const toast = useToast();
  const { data: person, error, loading, reload } = useQuery(`v2/people/${id}`, `/api/v2/people/${encodeURIComponent(id)}`);
  const [form, setForm] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (person) setForm({ title: person.title, body: person.body || '', relationship: person.relationship || '', contact: person.contact || '', aliases: (person.aliases || []).join(', ') });
  }, [person?.revision]); // eslint-disable-line
  if (loading || !form) return error ? <ErrorNotice error={error} onRetry={reload} /> : <Skeleton rows={4} />;
  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }));
  async function save(event) {
    event.preventDefault();
    setBusy(true);
    try {
      await patch(`/api/v2/people/${encodeURIComponent(id)}`, { title: form.title, body: form.body, expectedRevision: person.revision,
        properties: { relationship: form.relationship, contact: form.contact, aliases: form.aliases.split(',').map((a) => a.trim()).filter(Boolean) } });
      invalidate('');
      toast('Kişi güncellendi');
    } catch (err) { toast(err.message, { tone: 'error' }); } finally { setBusy(false); }
  }
  async function archive() {
    try {
      await del(`/api/v2/people/${encodeURIComponent(id)}`, { query: { expectedRevision: person.revision } });
      invalidate('');
      closePanel();
      toast('Kişi arşivlendi');
    } catch (err) { toast(err.message, { tone: 'error' }); }
  }
  return (
    <form onSubmit={save} style={{ display: 'grid', gap: 16 }}>
      <div className="person-head">
        <span className="avatar" aria-hidden="true">{form.title.slice(0, 1).toLocaleUpperCase('tr-TR')}</span>
        <div><h2 style={{ fontSize: 'var(--t-xl)' }}>{person.title}</h2><When value={person.updatedAt} prefix="Güncellendi " /></div>
      </div>
      <Field label="Ad"><input className="input" id="person-name" value={form.title} onChange={set('title')} required /></Field>
      <div className="form-grid">
        <Field label="İlişki"><input className="input" id="person-rel" value={form.relationship} onChange={set('relationship')} /></Field>
        <Field label="İletişim"><input className="input" id="person-contact" value={form.contact} onChange={set('contact')} /></Field>
      </div>
      <Field label="Diğer adları" hint="Virgülle ayır; konuşmalarda bu adlar geçince eşleşir."><input className="input" id="person-aliases" value={form.aliases} onChange={set('aliases')} /></Field>
      <Field label="Notlar"><textarea className="textarea" id="person-body" value={form.body} onChange={set('body')} rows={6} /></Field>
      <div className="form-actions" style={{ justifyContent: 'space-between' }}>
        <ConfirmButton size="sm" icon={Archive} confirmLabel="Arşivle?" onConfirm={archive}>Arşivle</ConfirmButton>
        <Button variant="primary" type="submit" busy={busy}>Kaydet</Button>
      </div>
    </form>
  );
}

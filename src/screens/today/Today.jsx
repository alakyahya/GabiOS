import React, { useMemo, useRef, useState } from 'react';
import { ChevronLeft, ChevronRight, MessageSquare, CheckCircle2, Circle, Plus, Wand2, ArrowRight, ImagePlus, X, Gavel, Sparkles } from 'lucide-react';
import { useQuery, invalidate } from '../../lib/store.js';
import { post, patch } from '../../lib/api.js';
import { Link, navigate } from '../../lib/router.js';
import { dayKey, shiftDay, fromDayKey, stamp, greeting, time, num, longDate, weekday, relative, plain } from '../../lib/format.js';
import { MOODS, TASK_STATUS } from '../../lib/labels.js';
import { Agent, Button, Section, Empty, Skeleton, ErrorNotice, Chip, useToast, IconButton, Badge, When } from '../../ui/index.jsx';
import { openPanel, openComposer } from '../../shell/ui-state.js';
import { usePrefs } from '../../shell/prefs.js';
import { DayCover } from './DayArt.jsx';

export function Today({ day: routeDay }) {
  const today = dayKey();
  const day = routeDay && /^\d{4}-\d{2}-\d{2}$/.test(routeDay) ? routeDay : today;
  const isToday = day === today;
  const prefs = usePrefs();
  const summary = useQuery(`day-summary?${day}`, '/api/day-summary', { query: { day } });
  const { data: overview } = useQuery('v3/overview', '/api/v3/overview');
  const s = summary.data;
  const agents = new Set((s?.work?.items || []).map((w) => w.agent));
  const go = (key) => navigate(key === today ? '/' : `/gun/${key}`, { keepScroll: true });

  return (
    <div className="page today">
      <DayCover
        day={day}
        isToday={isToday}
        nav={(
          <div className="today-top">
            <span className="stamp">{stamp(fromDayKey(day))}</span>
            <div className="day-nav">
              <IconButton icon={ChevronLeft} label="Önceki gün" onClick={() => go(shiftDay(day, -1))} />
              {!isToday && <Button size="sm" variant="quiet" onClick={() => go(today)}>Bugün</Button>}
              <IconButton icon={ChevronRight} label="Sonraki gün" disabled={isToday} onClick={() => go(shiftDay(day, 1))} />
            </div>
          </div>
        )}
        title={isToday ? <>{greeting()}{(prefs.displayName || overview?.owner_name) ? <>, <span>{prefs.displayName || overview?.owner_name}</span></> : null}.</> : <>{longDate(fromDayKey(day))} <span>{weekday(fromDayKey(day))}</span></>}
        lede={s ? <DaySentence summary={s} agents={agents.size} isToday={isToday} review={overview?.counts?.review} /> : '\u00a0'}
      />

      <WeekStrip day={day} today={today} onPick={go} />

      <div className="today-grid">
        <div className="today-main">
          <ErrorNotice error={summary.error} onRetry={summary.reload} />
          <WorkSection summary={s} loading={summary.loading} />
          <Decisions summary={s} />
          <MessageFlow day={day} total={s?.messages_total} />
        </div>
        <aside className="today-side">
          {isToday && overview?.counts?.review > 0 && <InboxTeaser count={overview.counts.review} />}
          <Journal day={day} entries={s?.journal?.items || []} />
          <Tasks day={day} summary={s} isToday={isToday} />
          {isToday && <Resume />}
        </aside>
      </div>
    </div>
  );
}

function DaySentence({ summary, agents, isToday, review }) {
  const parts = [];
  if (summary.messages_total) parts.push(`${agents || 1} ajanla ${num(summary.messages_total)} mesaj`);
  if (summary.decisions?.total) parts.push(`${summary.decisions.total} yeni karar`);
  if (summary.tasks?.completed?.total) parts.push(`${summary.tasks.completed.total} iş bitti`);
  if (!parts.length) return isToday ? 'Bugün henüz bir ajanla konuşmadın. Günün notunu yazarak başlayabilirsin.' : 'Bu günde kaydedilmiş bir konuşma ya da iş yok.';
  return <>{isToday ? 'Bugün ' : 'Bu gün '}{parts.join(' · ')}.{isToday && review ? <> Gelen kutusunda <Link to="/hafiza" className="link">{review} kayıt</Link> kararını bekliyor.</> : null}</>;
}

function WeekStrip({ day, today, onPick }) {
  const date = fromDayKey(day);
  const offset = (date.getUTCDay() + 6) % 7; // Monday first
  const monday = shiftDay(day, -offset);
  const days = Array.from({ length: 7 }, (_, i) => shiftDay(monday, i));
  const months = [...new Set(days.map((d) => d.slice(0, 7)))];
  const a = useQuery(`calendar?${months[0]}`, '/api/calendar', { query: { month: months[0] } });
  const b = useQuery(months[1] ? `calendar?${months[1]}` : null, '/api/calendar', { query: { month: months[1] } });
  const counts = { ...(a.data?.days || {}), ...(b.data?.days || {}) };
  const artA = useQuery(`day-art?month=${months[0]}`, '/api/day-art', { query: { month: months[0] } });
  const artB = useQuery(months[1] ? `day-art?month=${months[1]}` : null, '/api/day-art', { query: { month: months[1] } });
  const arts = Object.fromEntries([...(artA.data?.items || []), ...(artB.data?.items || [])].map((x) => [x.day, x]));
  const max = Math.max(1, ...days.map((d) => counts[d]?.messages || 0));
  const short = new Intl.DateTimeFormat('tr-TR', { weekday: 'short', timeZone: 'Europe/Istanbul' });
  return (
    <div className="week" role="group" aria-label="Hafta">
      <IconButton icon={ChevronLeft} label="Önceki hafta" onClick={() => onPick(shiftDay(day, -7))} />
      <div className="week-days">
        {days.map((d) => {
          const n = counts[d]?.messages || 0;
          const future = d > today;
          return (
            <button key={d} type="button" className="week-day" aria-pressed={d === day} disabled={future} onClick={() => onPick(d)}
              aria-label={`${longDate(fromDayKey(d))}, ${n} mesaj`} data-today={d === today}>
              {arts[d]?.url ? <img className="week-art" src={arts[d].url} alt="" loading="lazy" /> : <span className="week-art empty" aria-hidden="true" />}
              <span className="wd">{short.format(fromDayKey(d))}</span>
              <span className="dn">{Number(d.slice(8))}</span>
              <span className="heat" aria-hidden="true"><i style={{ width: `${n ? Math.max(12, (n / max) * 100) : 0}%` }} /></span>
              <span className="n tnum">{n ? num(n) : '—'}</span>
            </button>
          );
        })}
      </div>
      <IconButton icon={ChevronRight} label="Sonraki hafta" disabled={shiftDay(monday, 7) > today} onClick={() => onPick(shiftDay(day, 7) > today ? today : shiftDay(day, 7))} />
    </div>
  );
}

function WorkSection({ summary, loading }) {
  const items = summary?.work?.items || [];
  return (
    <Section title="Günden kalanlar" actions={summary?.work?.total > items.length ? <span className="count">{summary.work.total} oturum</span> : null}>
      <div className="panel">
        {loading ? <Skeleton rows={3} /> : items.length ? (
          <div className="list">
            {items.map((w) => (
              <Link key={`${w.agent}-${w.session_id}`} to={`/arsiv/konusma/${w.source.hash}?tur=${w.source.turn_idx}`} className="item work-item">
                <span className="time-col tnum">{time(w.first_at)}</span>
                <span className="item-main">
                  <span className="item-title">{w.title}</span>
                  <span className="item-sub"><Agent name={w.agent} /> {w.project && <>· {w.project}</>} · {num(w.messages)} mesaj{w.last_at && w.last_at !== w.first_at ? ` · ${time(w.last_at)}'e kadar` : ''}</span>
                </span>
                <ArrowRight size={15} className="muted" />
              </Link>
            ))}
          </div>
        ) : <Empty icon={MessageSquare} title="Bu günde çalışma oturumu yok">Ajanlarla yaptığın konuşmalar burada başlıklarıyla görünür.</Empty>}
      </div>
    </Section>
  );
}

function Decisions({ summary }) {
  const items = summary?.decisions?.items || [];
  if (!items.length) return null;
  return (
    <Section title="Bugün alınan kararlar">
      <div className="panel list">
        {items.map((d) => (
          <button key={d.id} type="button" className="item" style={{ gridTemplateColumns: '28px minmax(0,1fr) auto' }} onClick={() => openPanel('record', d.id)}>
            <span className="item-lead"><Gavel /></span>
            <span className="item-main"><span className="item-title">{d.title}</span><span className="item-sub">{d.project} · <Agent name={d.source.agent} /></span></span>
            <span className="item-meta tnum">{time(d.source.at)}</span>
          </button>
        ))}
      </div>
    </Section>
  );
}

function MessageFlow({ day, total }) {
  const [limit, setLimit] = useState(30);
  const { data, loading } = useQuery(`calendar?${day.slice(0, 7)}&day=${day}&limit=${limit}`, '/api/calendar', { query: { month: day.slice(0, 7), day, limit } });
  const items = data?.items || [];
  if (!total && !loading) return null;
  return (
    <Section title="Mesaj akışı" actions={<span className="count">{num(data?.total ?? total ?? 0)} mesaj</span>}>
      <ol className="flow">
        {items.map((m) => (
          <li key={m.id} data-agent={agentKeyOf(m.agent)} data-role={m.role}>
            <Link to={`/arsiv/konusma/${m.hash}?tur=${m.turn_idx}`} className="flow-row">
              <span className="time-col tnum">{time(m.at)}</span>
              <span className="flow-body">
                <span className="flow-who">{m.role === 'user' ? (m.origin === 'agent_task' ? 'Otomatik görev' : 'Sen') : m.agent} <span className="muted">· {m.title?.slice(0, 60)}</span></span>
                <span className="flow-text">{plain(m.preview)}</span>
              </span>
            </Link>
          </li>
        ))}
      </ol>
      {data && data.total > items.length && <div><Button size="sm" onClick={() => setLimit((l) => Math.min(l + 40, 80))} disabled={limit >= 80}>{limit >= 80 ? 'Kalanı Arşiv’de' : 'Daha fazla göster'}</Button></div>}
    </Section>
  );
}

const agentKeyOf = (name) => ({ Claude: 'claude', Codex: 'codex', Hermes: 'hermes', Antigravity: 'antigravity', Ollama: 'ollama', Gemini: 'gemini' }[name] || 'other');

function InboxTeaser({ count }) {
  const { data } = useQuery('v3/triage?limit=1', '/api/v3/triage', { query: { limit: 1 } });
  const auto = (data?.counts?.approve || 0) + (data?.counts?.dismiss || 0) + (data?.counts?.merged || 0);
  return (
    <Link to="/hafiza" className="teaser">
      <span className="teaser-icon"><Wand2 /></span>
      <span>
        <strong>{count} kayıt senin kararını bekliyor</strong>
        <span className="muted">{auto ? `GabiOS ${num(auto)} adayı kendisi ayıkladı; yalnızca belirsizler kaldı.` : 'Geçmiş konuşmalardan çıkan kalıcı kural adayları.'}</span>
      </span>
      <ArrowRight size={16} />
    </Link>
  );
}

function Journal({ day, entries }) {
  const toast = useToast();
  const existing = entries[0];
  const [text, setText] = useState('');
  const [mood, setMood] = useState(null);
  const [busy, setBusy] = useState(false);
  const { data: full } = useQuery(existing ? `v2/journal/${existing.id}` : null, `/api/v2/journal/${existing?.id}`);
  const currentMood = mood ?? existing?.mood ?? '';
  async function save() {
    if (!text.trim() && currentMood === (existing?.mood || '')) return;
    setBusy(true);
    try {
      if (existing && full) {
        const body = text.trim() ? [full.body, text.trim()].filter(Boolean).join('\n\n') : full.body;
        await patch(`/api/v2/journal/${existing.id}`, { body, properties: { mood: currentMood }, expectedRevision: full.revision });
      } else {
        await post('/api/v2/journal', { title: `Günlük · ${day}`, body: text.trim(), properties: { day, mood: currentMood } });
      }
      setText('');
      setMood(null);
      invalidate('');
      toast('Günlüğe eklendi');
    } catch (error) { toast(error.message, { tone: 'error' }); } finally { setBusy(false); }
  }
  return (
    <Section title="Günün notu" actions={<PhotoCover day={day} />}>
      <div className="panel journal">
        {existing?.body && <div className="journal-body">{existing.body}</div>}
        <textarea className="journal-input" id={`journal-${day}`} value={text} onChange={(e) => setText(e.target.value)}
          placeholder={existing ? 'Bir şey daha ekle…' : 'Bugün aklında ne var? Kısa bir not yeter.'} rows={3}
          onKeyDown={(e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) save(); }} />
        <div className="journal-foot">
          <div className="chips" role="group" aria-label="Ruh hâli">
            {MOODS.slice(0, 5).map((m) => <Chip key={m} pressed={currentMood === m} onClick={() => setMood(currentMood === m ? '' : m)}>{m}</Chip>)}
          </div>
          <Button size="sm" variant="primary" busy={busy} onClick={save} disabled={!text.trim() && currentMood === (existing?.mood || '')}>Kaydet</Button>
        </div>
      </div>
    </Section>
  );
}

function PhotoCover({ day }) {
  const toast = useToast();
  const input = useRef(null);
  const { data } = useQuery(`day-covers/${day}`, `/api/day-covers/${day}`);
  async function pick(event) {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    if (file.size > 8e6) { toast('En fazla 8 MB görsel seçebilirsin.', { tone: 'error' }); return; }
    const dataUrl = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result);
      reader.onerror = reject;
      reader.readAsDataURL(file);
    });
    try {
      await post(`/api/day-covers/${day}`, { data: dataUrl, filename: file.name, caption: '', expectedRevision: data?.revision ?? 0 }, { timeout: 60000 });
      invalidate(`day-covers/${day}`);
      toast('Günün kapağı eklendi');
    } catch (error) { toast(error.message, { tone: 'error' }); }
  }
  async function clear() {
    try {
      await post(`/api/day-covers/${day}/clear`, { expectedRevision: data.revision });
      invalidate(`day-covers/${day}`);
    } catch (error) { toast(error.message, { tone: 'error' }); }
  }
  return (
    <>
      <input ref={input} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={pick} />
      {data?.cover ? (
        <span className="cover-thumb">
          <img src={data.cover.url} alt={`${day} günün kapağı`} width="36" height="24" />
          <button type="button" className="icon-btn" aria-label="Kapağı kaldır" onClick={clear}><X /></button>
        </span>
      ) : <IconButton icon={ImagePlus} label="Günün kapağını seç" onClick={() => input.current?.click()} />}
    </>
  );
}

function Tasks({ day, summary, isToday }) {
  const toast = useToast();
  const { data: workspace } = useQuery('v2/workspace', '/api/v2/workspace');
  const [title, setTitle] = useState('');
  const open = useMemo(() => (workspace?.tasks || [])
    .filter((t) => !t.archived && t.status !== 'done')
    .sort((a, b) => (a.due_date || '9999').localeCompare(b.due_date || '9999') || ({ high: 0, normal: 1, low: 2 }[a.priority] - { high: 0, normal: 1, low: 2 }[b.priority])), [workspace]);
  const done = summary?.tasks?.completed?.items || [];
  async function add(event) {
    event.preventDefault();
    if (!title.trim()) return;
    try {
      await post('/api/v2/tasks', { title: title.trim(), properties: { status: 'todo', due_date: isToday ? day : '' } });
      setTitle('');
      invalidate('');
    } catch (error) { toast(error.message, { tone: 'error' }); }
  }
  async function complete(task) {
    try {
      await patch(`/api/v2/tasks/${task.id}`, { properties: { status: 'done' }, expectedRevision: task.revision });
      invalidate('');
      toast('İş tamamlandı', { action: { label: 'Geri al', run: async () => {
        const fresh = await (await fetch(`/api/v2/tasks/${task.id}`)).json();
        await patch(`/api/v2/tasks/${task.id}`, { properties: { status: task.status }, expectedRevision: fresh.revision });
        invalidate('');
      } } });
    } catch (error) { toast(error.message, { tone: 'error' }); }
  }
  return (
    <Section title="İşler" actions={<Link to="/projeler/isler" className="link" style={{ fontSize: 12 }}>Pano</Link>}>
      <div className="panel">
        <form onSubmit={add} className="quick-add">
          <Plus size={15} aria-hidden="true" />
          <input id="quick-task" value={title} onChange={(e) => setTitle(e.target.value)} placeholder={isToday ? 'Bugün için iş ekle' : 'İş ekle'} aria-label="Yeni iş" />
        </form>
        {open.length || done.length ? (
          <ul className="list task-list">
            {open.slice(0, 7).map((t) => (
              <li key={t.id} className="task-row">
                <button type="button" className="task-check" aria-label={`${t.title} tamamlandı olarak işaretle`} onClick={() => complete(t)}><Circle /></button>
                <button type="button" className="task-title" onClick={() => openPanel('task', t.id)}>
                  <span>{t.title}</span>
                  <span className="item-sub">{[t.project !== 'Kişisel' && t.project, t.due_date && (t.due_date < day ? `gecikti · ${t.due_date}` : t.due_date === day ? 'bugün' : t.due_date), t.status !== 'todo' && TASK_STATUS[t.status]?.label].filter(Boolean).join(' · ')}</span>
                </button>
              </li>
            ))}
            {done.map((t) => (
              <li key={t.id} className="task-row done">
                <span className="task-check" aria-hidden="true"><CheckCircle2 /></span>
                <button type="button" className="task-title" onClick={() => openPanel('task', t.id)}><span>{t.title}</span></button>
              </li>
            ))}
          </ul>
        ) : <Empty icon={CheckCircle2} title="Açık iş yok">Yukarıdan hızlıca ekleyebilir ya da projelerde iş panosunu kullanabilirsin.</Empty>}
        {open.length > 7 && <Link to="/projeler/isler" className="more-link">{open.length - 7} iş daha</Link>}
      </div>
    </Section>
  );
}

function Resume() {
  const { data } = useQuery('conversation-list?resume', '/api/conversation-list', { query: { limit: 30 } });
  const projects = [];
  const seen = new Set();
  for (const c of data?.items || []) {
    const key = c.project || c.display_title;
    if (!c.project || seen.has(key)) continue;
    seen.add(key);
    projects.push(c);
    if (projects.length === 5) break;
  }
  if (!projects.length) return null;
  return (
    <Section title="Kaldığın yer">
      <div className="panel list">
        {projects.map((c) => (
          <Link key={c.hash} to={`/arsiv/konusma/${c.hash}`} className="item" style={{ gridTemplateColumns: 'minmax(0,1fr) auto' }}>
            <span className="item-main">
              <span className="item-title">{c.project}</span>
              <span className="item-sub"><Agent name={c.agent} /> · {c.display_title}</span>
            </span>
            <span className="item-meta">{relative(c.last_at)}</span>
          </Link>
        ))}
      </div>
    </Section>
  );
}

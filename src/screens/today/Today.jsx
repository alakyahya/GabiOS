import React, { useMemo, useRef, useState } from 'react';
import { ChevronLeft, ChevronRight, MessageSquare, CheckCircle2, Circle, Plus, ArrowRight, ImagePlus, X } from 'lucide-react';
import { useQuery } from '../../lib/store.js';
import { api, post, patch } from '../../lib/api.js';
import { at, dayPath } from '../../lib/data.js';
import { Link, navigate, ahead, behind } from '../../lib/router.js';
import { dayKey, shiftDay, weekOf, fromDayKey, greeting, time, num, longDate, weekday, relative, plain } from '../../lib/format.js';
import { MOODS, TASK_STATUS, agentKey } from '../../lib/labels.js';
import { Agent, Button, Section, Empty, Skeleton, ErrorNotice, Chip, useToast, IconButton } from '../../ui/index.jsx';
import { opens } from '../../shell/ui-state.js';
import { useMotion, usePrefs } from '../../shell/prefs.js';
import { DayCover } from './DayArt.jsx';
import { SmallDrawing } from './Drawing.jsx';

const near = (day) => ahead(() => behind(dayPath(day)));

export function Today({ day: routeDay }) {
  const today = dayKey();
  const day = routeDay && /^\d{4}-\d{2}-\d{2}$/.test(routeDay) ? routeDay : today;
  const isToday = day === today;
  const prefs = usePrefs();
  const summary = useQuery(at.day(day));
  const { data: overview } = useQuery(at.overview);
  const s = summary.data;
  const go = (key) => navigate(dayPath(key), { keepScroll: true });

  const name = prefs.displayName || overview?.owner_name;

  return (
    <div className="page today">
      <DayCover
        day={day}
        isToday={isToday}
        nav={(
          <div className="day-nav">
            <IconButton icon={ChevronLeft} label="Önceki gün" {...near(shiftDay(day, -1))} onClick={() => go(shiftDay(day, -1))} />
            <IconButton icon={ChevronRight} label="Sonraki gün" disabled={isToday} {...near(shiftDay(day, 1))} onClick={() => go(shiftDay(day, 1))} />
            {!isToday && <Button size="sm" variant="quiet" {...near(today)} onClick={() => go(today)}>Bugüne dön</Button>}
          </div>
        )}
        greeting={isToday ? `${greeting()}${name ? `, ${name}` : ''}.` : ''}
        lede={s ? <DaySentence summary={s} isToday={isToday} review={overview?.counts?.review} /> : '\u00a0'}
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

const sentence = (parts) => (parts.length > 1 ? `${parts.slice(0, -1).join(', ')} ve ${parts.at(-1)}` : parts[0]);

function DaySentence({ summary, isToday, review }) {
  const parts = [];
  if (summary.messages_total) parts.push(`${summary.work.agents || 1} ajanla ${num(summary.messages_total)} mesaj`);
  if (summary.decisions?.total) parts.push(`${summary.decisions.total} yeni karar`);
  if (summary.tasks?.completed?.total) parts.push(`${summary.tasks.completed.total} iş bitti`);
  if (!parts.length) return isToday ? 'Bugün henüz bir ajanla konuşmadın. Günün notunu yazarak başlayabilirsin.' : 'Bu günde kaydedilmiş bir konuşma ya da iş yok.';
  return <>{isToday ? 'Bugün ' : 'Bu gün '}{sentence(parts)}.{isToday && review ? <> Gelen kutusunda <Link to="/hafiza" className="link">{review} kayıt</Link> kararını bekliyor.</> : null}</>;
}

function WeekStrip({ day, today, onPick }) {
  const days = weekOf(day);
  const [first, second] = [...new Set(days.map((d) => d.slice(0, 7)))];
  const a = useQuery(at.counts(first));
  const b = useQuery(second ? at.counts(second) : null, { keepPrevious: false });
  const counts = { ...a.data?.days, ...b.data?.days };
  const artA = useQuery(at.arts(first));
  const artB = useQuery(second ? at.arts(second) : null, { keepPrevious: false });
  const arts = Object.fromEntries([...(artA.data?.items || []), ...(artB.data?.items || [])].map((x) => [x.day, x]));
  const [looking, setLooking] = useState(null);
  const moving = useMotion();
  return (
    <div className="week" role="group" aria-label="Hafta">
      <IconButton icon={ChevronLeft} label="Önceki hafta" {...near(shiftDay(day, -7))} onClick={() => onPick(shiftDay(day, -7))} />
      <div className="week-days">
        {days.map((d) => {
          const n = counts[d]?.messages || 0;
          const future = d > today;
          const soon = near(d);
          return (
            <button key={d} type="button" className="week-day" aria-pressed={d === day} disabled={future} {...soon} onClick={() => onPick(d)}
              onPointerEnter={() => { setLooking(d); soon.onPointerEnter(); }} onPointerLeave={() => { setLooking(null); soon.onPointerLeave(); }}
              aria-label={`${longDate(fromDayKey(d))}, ${n} mesaj`} data-today={d === today}>
              {arts[d]?.url ? <span className="week-art"><SmallDrawing art={arts[d]} playing={moving && looking === d} /></span> : <span className="week-art empty" aria-hidden="true" />}
              <span className="dn">{Number(d.slice(8))}</span>
              <span className="wd">{weekday(fromDayKey(d))}</span>
              <span className="n tnum">{n ? `${num(n)} mesaj` : ''}</span>
            </button>
          );
        })}
      </div>
      <IconButton icon={ChevronRight} label="Sonraki hafta" disabled={shiftDay(days[0], 7) > today} onClick={() => onPick(shiftDay(day, 7) > today ? today : shiftDay(day, 7))} />
    </div>
  );
}

/** The day as a ledger: one entry per project, the person's conversations first; the same order given again and again is one line. */
function WorkSection({ summary, loading }) {
  const { projects = [], total = 0, yours = 0 } = summary?.work || {};
  const count = [yours && `${num(yours)} konuşma`, total > yours && `${num(total - yours)} ajan oturumu`].filter(Boolean).join(', ');
  return (
    <Section title="Ne üzerinde çalışıldı" actions={count ? <span className="count">{count}</span> : null}>
      {loading ? <Skeleton rows={4} /> : projects.length ? (
        <div className="list">{projects.map((p) => <WorkProject key={p.project || '-'} entry={p} />)}</div>
      ) : <Empty icon={MessageSquare} title="Bu günde çalışma oturumu yok">Ajanlarla yaptığın konuşmalar burada projelerine göre görünür.</Empty>}
    </Section>
  );
}

function WorkProject({ entry }) {
  const [all, setAll] = useState(false);
  const yours = entry.items.filter((w) => w.yours).length;
  const shown = all ? entry.items : entry.items.slice(0, Math.min(Math.max(yours, 2), 4));
  const hidden = entry.lines_total - shown.length;
  return (
    <article className="work-project">
      <header>
        <h3>{entry.project || 'Projesiz'}</h3>
        <span className="count">{num(entry.messages)} mesaj</span>
      </header>
      <ul>
        {shown.map((w) => (
          <li key={w.source.hash}>
            <Link to={`/arsiv/konusma/${w.source.hash}?tur=${w.source.turn_idx}`} className="work-line">
              <span className="time-col tnum">{time(w.first_at)}</span>
              <span className="work-title">{w.title}</span>
              <span className="work-meta"><Agent name={w.agent} />{w.sessions > 1 ? `${num(w.sessions)} kez` : `${num(w.messages)} mesaj`}</span>
            </Link>
          </li>
        ))}
        {hidden > 0 && (all
          ? <li className="work-more muted">{num(hidden)} başlık daha Arşiv'de</li>
          : <li><button type="button" className="work-more" onClick={() => setAll(true)}>{num(hidden)} başlık daha</button></li>)}
      </ul>
    </article>
  );
}

function Decisions({ summary }) {
  const items = summary?.decisions?.items || [];
  if (!items.length) return null;
  return (
    <Section title="Alınan kararlar">
      <div className="panel list">
        {items.map((d) => (
          <button key={d.id} type="button" className="item" style={{ gridTemplateColumns: 'minmax(0,1fr) auto' }} {...opens('record', d.id)}>
            <span className="item-main"><span className="item-title">{d.title}</span><span className="item-sub">{d.project} · <Agent name={d.source.agent} /></span></span>
            <span className="item-meta tnum">{time(d.source.at)}</span>
          </button>
        ))}
      </div>
    </Section>
  );
}

/** Messages in order; the same automatic prompt sent many times is one line with a count. */
function MessageFlow({ day, total }) {
  const [show, setShow] = useState(10);
  const { data, loading } = useQuery(at.messages(day));
  const rows = useMemo(() => {
    const seen = new Map();
    for (const m of data?.items || []) {
      const text = plain(m.preview);
      const key = `${m.role}|${m.agent}|${text}`;
      if (seen.has(key)) seen.get(key).times += 1;
      else seen.set(key, { ...m, text, times: 1 });
    }
    return [...seen.values()];
  }, [data]);
  if (!total && !loading) return null;
  return (
    <Section title="Mesaj akışı" actions={<span className="count">{num(data?.total ?? total ?? 0)} mesaj</span>}>
      <ol className="flow">
        {rows.slice(0, show).map((m) => (
          <li key={m.id} data-agent={agentKey(m.agent)} data-role={m.role}>
            <Link to={`/arsiv/konusma/${m.hash}?tur=${m.turn_idx}`} className="flow-row">
              <span className="time-col">{time(m.at)}</span>
              <span className="flow-body">
                <span className="flow-who">{m.role === 'user' ? (m.origin === 'agent_task' ? 'Otomatik görev' : 'Sen') : m.agent}
                  {m.title && !m.text.startsWith(m.title.slice(0, 24)) && <span className="muted">{m.title}</span>}
                  {m.times > 1 && <span className="count">{num(m.times)} kez</span>}</span>
                <span className="flow-text">{m.text}</span>
              </span>
            </Link>
          </li>
        ))}
      </ol>
      {rows.length > show ? <div><Button size="sm" onClick={() => setShow((n) => n + 20)}>Daha fazla göster</Button></div>
        : data?.total > data?.items.length && <p className="muted">Günün kalan mesajları <Link to="/arsiv" className="link">Arşiv'de</Link>.</p>}
    </Section>
  );
}

function InboxTeaser({ count }) {
  const { data } = useQuery(at.triage(1));
  const auto = (data?.counts?.approve || 0) + (data?.counts?.dismiss || 0) + (data?.counts?.merged || 0);
  return (
    <Link to="/hafiza" className="teaser">
      <b className="tnum">{num(count)}</b>
      <span>
        <strong>kayıt kararını bekliyor</strong>
        <span>{auto ? `Diğer ${num(auto)} aday kendiliğinden ayıklandı.` : 'Geçmiş konuşmalardan çıkan kalıcı kural adayları.'}</span>
      </span>
      <ArrowRight size={18} aria-hidden="true" />
    </Link>
  );
}

function Journal({ day, entries }) {
  const toast = useToast();
  const existing = entries[0];
  const [text, setText] = useState('');
  const [mood, setMood] = useState(null);
  const [busy, setBusy] = useState(false);
  const currentMood = mood ?? existing?.mood ?? '';
  async function save() {
    if (!text.trim() && currentMood === (existing?.mood || '')) return;
    setBusy(true);
    try {
      if (existing) {
        const body = [existing.body, text.trim()].filter(Boolean).join('\n\n');
        await patch(`/api/v2/journal/${existing.id}`, { body, properties: { mood: currentMood }, expectedRevision: existing.source.revision });
      } else {
        await post('/api/v2/journal', { title: `Günlük · ${day}`, body: text.trim(), properties: { day, mood: currentMood } });
      }
      setText('');
      setMood(null);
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
  const { data } = useQuery(at.cover(day));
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
      toast('Günün kapağı eklendi');
    } catch (error) { toast(error.message, { tone: 'error' }); }
  }
  async function clear() {
    try {
      await post(`/api/day-covers/${day}/clear`, { expectedRevision: data.revision });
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
  const { data: workspace } = useQuery(at.workspace);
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
    } catch (error) { toast(error.message, { tone: 'error' }); }
  }
  async function complete(task) {
    try {
      await patch(`/api/v2/tasks/${task.id}`, { properties: { status: 'done' }, expectedRevision: task.revision });
      toast('İş tamamlandı', { action: { label: 'Geri al', run: async () => {
        const fresh = await api(at.task(task.id));
        await patch(`/api/v2/tasks/${task.id}`, { properties: { status: task.status }, expectedRevision: fresh.revision });
      } } });
    } catch (error) { toast(error.message, { tone: 'error' }); }
  }
  return (
    <Section title="İşler" actions={<Link to="/projeler/isler" className="link">Pano</Link>}>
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
                <button type="button" className="task-title" {...opens('task', t.id)}>
                  <span>{t.title}</span>
                  <span className="item-sub">{[t.project !== 'Kişisel' && t.project, t.due_date && (t.due_date < day ? `gecikti · ${t.due_date}` : t.due_date === day ? 'bugün' : t.due_date), t.status !== 'todo' && TASK_STATUS[t.status]?.label].filter(Boolean).join(' · ')}</span>
                </button>
              </li>
            ))}
            {done.map((t) => (
              <li key={t.id} className="task-row done">
                <span className="task-check" aria-hidden="true"><CheckCircle2 /></span>
                <button type="button" className="task-title" {...opens('task', t.id)}><span>{t.title}</span></button>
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
  const { data } = useQuery(at.recent);
  const projects = [];
  const seen = new Set();
  for (const c of data?.items || []) {
    const key = c.project || c.title;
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
              <span className="item-sub"><Agent name={c.agent} /> · {c.title}</span>
            </span>
            <span className="item-meta">{relative(c.last_at)}</span>
          </Link>
        ))}
      </div>
    </Section>
  );
}

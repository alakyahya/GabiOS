import React, { useEffect, useMemo } from 'react';
import { ChevronLeft, ChevronRight, Brush, KeyRound, BookOpen, Gavel, CheckCircle2 } from 'lucide-react';
import { useQuery, fetchQuery } from '../../lib/store.js';
import { api } from '../../lib/api.js';
import { Link, useLocation, setParams } from '../../lib/router.js';
import { dayKey, num } from '../../lib/format.js';
import { agentKey } from '../../lib/labels.js';
import { IconButton, Button, Agent } from '../../ui/index.jsx';
import { openPanel } from '../../shell/ui-state.js';
import { BUSY, moodLabel } from './DayArt.jsx';

export const MONTHS = ['Ocak', 'Şubat', 'Mart', 'Nisan', 'Mayıs', 'Haziran', 'Temmuz', 'Ağustos', 'Eylül', 'Ekim', 'Kasım', 'Aralık'];
const WEEKDAYS = ['Pzt', 'Sal', 'Çar', 'Per', 'Cum', 'Cmt', 'Paz'];

const monthLoader = (month) => (signal) => api('/api/v3/month', { query: { month }, signal });
const warmed = new Set();

/** Fetch a neighbouring month and its drawings while the browser is idle, so paging feels instant. */
function warmMonth(month) {
  if (warmed.has(month)) return;
  warmed.add(month);
  fetchQuery(`v3/month?${month}`, monthLoader(month)).then((data) => {
    Object.values(data?.art || {}).forEach((a) => {
      if (!a.url) return;
      const img = new Image();
      img.decoding = 'async';
      img.src = a.url;
    });
  }).catch(() => warmed.delete(month));
}

function shiftMonth(month, delta) {
  const [y, m] = month.split('-').map(Number);
  const date = new Date(Date.UTC(y, m - 1 + delta, 1));
  return `${date.getUTCFullYear()}-${String(date.getUTCMonth() + 1).padStart(2, '0')}`;
}

/** The calendar: every lived day is an illustrated card with what happened on it. */
export function CalendarMonth() {
  const location = useLocation();
  const today = dayKey();
  const month = /^\d{4}-\d{2}$/.test(location.search.get('ay') || '') ? location.search.get('ay') : today.slice(0, 7);
  const { data: raw, loading } = useQuery(`v3/month?${month}`, monthLoader(month));
  // The previous month's answer is never drawn under a new month's header.
  const data = raw?.month === month ? raw : null;
  const { data: status } = useQuery('day-art/status', '/api/day-art/status');
  const [y, m] = month.split('-').map(Number);
  const weeks = useMemo(() => {
    const first = new Date(Date.UTC(y, m - 1, 1));
    const lead = (first.getUTCDay() + 6) % 7;
    const count = new Date(Date.UTC(y, m, 0)).getUTCDate();
    const cells = [...Array(lead).fill(null), ...Array.from({ length: count }, (_, i) => `${month}-${String(i + 1).padStart(2, '0')}`)];
    while (cells.length % 7) cells.push(null);
    return Array.from({ length: cells.length / 7 }, (_, i) => cells.slice(i * 7, i * 7 + 7));
  }, [month, y, m]);
  const days = data?.days || {};
  const art = data?.art || {};
  const max = Math.max(1, ...Object.values(days).map((d) => d.messages));
  const panel = location.search.get('panel');
  useEffect(() => {
    if (!data) return undefined;
    const idle = window.requestIdleCallback || ((fn) => setTimeout(fn, 400));
    const cancel = window.cancelIdleCallback || clearTimeout;
    const handle = idle(() => {
      warmMonth(shiftMonth(month, -1));
      if (month < today.slice(0, 7)) warmMonth(shiftMonth(month, 1));
    });
    return () => cancel(handle);
  }, [data, month, today]);

  return (
    <div className="page full calendar-page">
      <header className="calendar-head">
        <div className="calendar-title">
          <div className="calendar-nav">
            <IconButton icon={ChevronLeft} label="Önceki ay" onClick={() => setParams({ ay: shiftMonth(month, -1) })} />
            <h1>{MONTHS[m - 1]} <span>{y}</span></h1>
            <IconButton icon={ChevronRight} label="Sonraki ay" disabled={month >= today.slice(0, 7)} onClick={() => setParams({ ay: shiftMonth(month, 1) })} />
            {month !== today.slice(0, 7) && <Button size="sm" variant="quiet" onClick={() => setParams({ ay: null })}>Bu ay</Button>}
          </div>
          <YearStrip year={y} month={month} today={today} />
        </div>
        <MonthSummary data={data} status={status} />
      </header>

      <div className="calendar-grid" role="grid" aria-label={`${MONTHS[m - 1]} ${y}`} aria-busy={loading}>
        <div className="calendar-row calendar-weekdays" role="row">
          {WEEKDAYS.map((w) => <div key={w} className="label" role="columnheader">{w}</div>)}
          <div className="label week-total-head" role="columnheader">Hafta</div>
        </div>
        {weeks.map((week, i) => {
          const totals = week.reduce((acc, d) => {
            const info = d && days[d];
            if (info) {
              acc.messages += info.messages;
              if (info.top_project) acc.projects.add(info.top_project);
            }
            return acc;
          }, { messages: 0, projects: new Set() });
          return (
            <div key={i} className="calendar-row" role="row">
              {week.map((d, j) => (d
                ? <DayCell key={d} day={d} info={days[d]} art={art[d]} max={max} today={today} loaded={Boolean(data)} selected={panel === `day:${d}`} />
                : <div key={`pad-${i}-${j}`} className="cal-cell pad" aria-hidden="true" />))}
              <div className="week-total" role="gridcell">
                <b className="tnum">{totals.messages ? num(totals.messages) : '—'}</b>
                <span>{totals.messages ? 'mesaj' : 'sessiz hafta'}</span>
                {totals.projects.size > 0 && <span className="week-projects">{[...totals.projects].slice(0, 3).join(' · ')}</span>}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function DayCell({ day, info, art, max, today, loaded, selected }) {
  const future = day > today;
  const lived = info && (info.messages || info.journal || info.records || info.tasks_done);
  const agents = Object.entries(info?.agents || {}).sort((a, b) => b[1] - a[1]);
  const busy = art && BUSY[art.status];
  const open = () => !future && openPanel('day', day);
  return (
    <div role="gridcell" className={`cal-cell ${future ? 'future' : ''} ${!loaded ? 'loading' : lived ? 'lived' : 'quiet'} ${day === today ? 'today' : ''}`} aria-selected={selected}>
      <button type="button" className="cal-button" onClick={open} disabled={future}
        aria-label={`${Number(day.slice(8))}${art?.title ? `, ${art.title}` : ''}${info?.messages ? `, ${info.messages} mesaj` : ', boş gün'}`}>
        <span className="cal-art" style={art?.palette?.length ? { '--art-a': art.palette[0], '--art-b': art.palette[1] || art.palette[0] } : undefined}>
          {art?.url ? <img src={art.url} alt="" loading="lazy" decoding="async" /> : (
            <span className="cal-art-empty">{future || !loaded ? null : busy ? <span className="spinner" /> : lived ? <Brush aria-hidden="true" /> : <span className="quiet-day">boş gün</span>}</span>
          )}
          {art?.caption && <span className="cal-caption">{art.caption}</span>}
          <span className="cal-date"><b>{Number(day.slice(8))}</b></span>
          {info && (info.journal || info.records || info.tasks_done) ? (
            <span className="cal-flags">
              {info.journal && <span title={info.mood ? `Günlük · ${info.mood}` : 'Günlük notu var'}><BookOpen /></span>}
              {info.records > 0 && <span title={`${info.records} yeni kayıt`}><Gavel /></span>}
              {info.tasks_done > 0 && <span title={`${info.tasks_done} iş bitti`}><CheckCircle2 /></span>}
            </span>
          ) : null}
        </span>
        <span className="cal-body">
          <span className="cal-title">{art?.title || (busy ? BUSY[art.status] : info?.top_project || (lived ? 'Çizim sırada' : ''))}</span>
          <span className="cal-meta">
            <span className="cal-agents" aria-hidden="true">{agents.slice(0, 4).map(([name]) => <i key={name} data-agent={agentKey(name)} style={{ background: 'var(--agent)' }} />)}</span>
            {info?.top_project && art?.title && <span className="cal-project">{info.top_project}</span>}
            {info?.mood && <span className="cal-mood">{info.mood}</span>}
          </span>
          <span className="cal-heat" aria-hidden="true"><i style={{ width: `${info?.messages ? Math.max(6, (info.messages / max) * 100) : 0}%` }} /></span>
        </span>
      </button>
    </div>
  );
}

function MonthSummary({ data, status }) {
  const c = status?.coverage;
  const t = data?.totals;
  return (
    <div className="month-summary">
      <dl className="month-stats">
        <div><dt>Mesaj</dt><dd className="tnum">{t ? num(t.messages) : '—'}</dd></div>
        <div><dt>Dolu gün</dt><dd className="tnum">{t ? num(t.active_days) : '—'}</dd></div>
        <div><dt>Yeni kayıt</dt><dd className="tnum">{t ? num(t.records) : '—'}</dd></div>
        <div><dt>Çizim</dt><dd className="tnum">{t ? num(t.drawn) : '—'}</dd></div>
      </dl>
      <div className="month-mix">
        {data?.projects?.length > 0 && (
          <div className="month-projects">
            <span className="label">Bu ayın projeleri</span>
            <div>{data.projects.map(([name, count]) => <span key={name} className="month-project">{name} <em className="tnum">{num(count)}</em></span>)}</div>
          </div>
        )}
        {data?.agents?.length > 0 && (
          <div className="month-agents" aria-label="Ajanlara göre mesaj dağılımı">
            <div className="agent-bar">{data.agents.map(([name, count]) => <i key={name} data-agent={agentKey(name)} style={{ flex: count, background: 'var(--agent)' }} title={`${name}: ${num(count)}`} />)}</div>
            <div className="agent-legend">{data.agents.slice(0, 5).map(([name]) => <Agent key={name} name={name} />)}</div>
          </div>
        )}
      </div>
      {c?.waiting_for_key && (
        <Link to="/sistem/ayarlar" className="teaser compact">
          <span className="teaser-icon"><KeyRound /></span>
          <span><strong>İlk çizimler API anahtarını bekliyor</strong><span className="muted">Anahtarını Ayarlar'daki alana gir; geçmiş günler sırayla çizilir.</span></span>
        </Link>
      )}
      {c && !c.waiting_for_key && <p className="muted month-coverage">{num(c.drawn)} / {num(c.active_days)} dolu gün çizildi{status?.running && status?.current ? ` · şu an ${status.current} çiziliyor` : ''}. Boş günler çizilmez.</p>}
    </div>
  );
}

function YearStrip({ year, month, today }) {
  const { data } = useQuery(`v3/year?${year}`, '/api/v3/year', { query: { year } });
  const months = data?.months || {};
  const max = Math.max(1, ...Object.values(months).map((v) => v.messages));
  return (
    <div className="year-strip" role="group" aria-label={`${year} yılı`}>
      {MONTHS.map((name, i) => {
        const key = `${year}-${String(i + 1).padStart(2, '0')}`;
        const info = months[key] || { messages: 0 };
        const future = key > today.slice(0, 7);
        return (
          <button key={key} type="button" className="year-month" aria-pressed={key === month} disabled={future}
            title={`${name}: ${num(info.messages)} mesaj, ${info.active_days || 0} dolu gün, ${info.drawn || 0} çizim`} onClick={() => setParams({ ay: key === today.slice(0, 7) ? null : key })}>
            <i style={{ opacity: info.messages ? 0.25 + 0.75 * (info.messages / max) : 0.08 }} />
            <span>{name.slice(0, 3)}</span>
          </button>
        );
      })}
    </div>
  );
}

export { moodLabel };

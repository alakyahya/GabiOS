import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ChevronLeft, ChevronRight, BookOpen, Gavel, CheckCircle2 } from 'lucide-react';
import { useQuery, warm } from '../../lib/store.js';
import { at, calendarMonth } from '../../lib/data.js';
import { Link, useLocation, setParams, ahead } from '../../lib/router.js';
import { dayKey, num } from '../../lib/format.js';
import { agentKey } from '../../lib/labels.js';
import { IconButton, Button, Agent } from '../../ui/index.jsx';
import { opens } from '../../shell/ui-state.js';
import { BUSY, MotionButton } from './DayArt.jsx';
import { SmallDrawing } from './Drawing.jsx';
import { useMotion } from '../../shell/prefs.js';

export const MONTHS = ['Ocak', 'Şubat', 'Mart', 'Nisan', 'Mayıs', 'Haziran', 'Temmuz', 'Ağustos', 'Eylül', 'Ekim', 'Kasım', 'Aralık'];
const WEEKDAYS = ['Pazartesi', 'Salı', 'Çarşamba', 'Perşembe', 'Cuma', 'Cumartesi', 'Pazar'];

function shiftMonth(month, delta) {
  const [y, m] = month.split('-').map(Number);
  const date = new Date(Date.UTC(y, m - 1 + delta, 1));
  return `${date.getUTCFullYear()}-${String(date.getUTCMonth() + 1).padStart(2, '0')}`;
}

const AT_ONCE = 5;

/** The month comes alive once when it opens: a few pictures at a time, newest first, each for one round of its film. */
function useWave(month, art) {
  const moving = useMotion();
  const order = Object.keys(art).filter((d) => art[d].mini).sort().reverse();
  const [state, setState] = useState({ month, over: new Set() });
  const over = state.month === month ? state.over : new Set();
  const finish = useCallback((day) => setState((s) => ({ month, over: new Set(s.month === month ? s.over : []).add(day) })), [month]);
  const playing = moving ? order.filter((d) => !over.has(d)).slice(0, AT_ONCE) : [];
  return { playing: new Set(playing), finish };
}

/** The calendar: every lived day is an illustrated card with what happened on it. */
export function CalendarMonth() {
  const location = useLocation();
  const today = dayKey();
  const month = calendarMonth(location.search);
  const { data, loading } = useQuery(at.month(month), { keepPrevious: false }); // another month's days never stand under this month's name
  const { data: status } = useQuery(at.drawing);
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
  const panel = location.search.get('panel');
  const wave = useWave(month, art);
  const ready = Boolean(data);
  useEffect(() => { // the months on either side are there before somebody turns the page
    if (!ready) return undefined;
    const timer = setTimeout(() => warm([at.month(shiftMonth(month, -1)), ...(month < today.slice(0, 7) ? [at.month(shiftMonth(month, 1))] : [])]), 300);
    return () => clearTimeout(timer);
  }, [ready, month, today]);

  return (
    <div className="page full calendar-page">
      <header className="calendar-head">
        <h1>{MONTHS[m - 1]} <span>{y}</span></h1>
        <div className="calendar-nav">
          <IconButton icon={ChevronLeft} label="Önceki ay" onClick={() => setParams({ ay: shiftMonth(month, -1) })} />
          <IconButton icon={ChevronRight} label="Sonraki ay" disabled={month >= today.slice(0, 7)} onClick={() => setParams({ ay: shiftMonth(month, 1) })} />
          {month !== today.slice(0, 7) && <Button size="sm" variant="quiet" onClick={() => setParams({ ay: null })}>Bu ay</Button>}
          <MotionButton shown={Object.values(art).some((a) => a.animated)} />
        </div>
        <YearStrip year={y} month={month} today={today} />
      </header>
      <MonthSummary data={data} status={status} />

      <div className="calendar-grid" role="grid" aria-label={`${MONTHS[m - 1]} ${y}`} aria-busy={loading}>
        <div className="calendar-row calendar-weekdays" role="row">
          {WEEKDAYS.map((w) => <div key={w} role="columnheader" aria-label={w} data-short={w === 'Cumartesi' ? 'Cmt' : w === 'Pazartesi' ? 'Pzt' : w.slice(0, 3)}><span>{w}</span></div>)}
          <div className="week-total-head" role="columnheader">Hafta</div>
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
                ? <DayCell key={d} day={d} info={days[d]} art={art[d]} today={today} loaded={Boolean(data)} selected={panel === `day:${d}`} turn={wave.playing.has(d)} onTurnEnd={wave.finish} />
                : <div key={`pad-${i}-${j}`} className="cal-cell pad" aria-hidden="true" />))}
              <div className="week-total" role="gridcell">
                {totals.messages > 0 && <><b className="tnum">{num(totals.messages)}</b><span>mesaj</span></>}
                {[...totals.projects].slice(0, 3).map((name) => <span key={name} className="week-project">{name}</span>)}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function DayCell({ day, info, art, today, loaded, selected, turn, onTurnEnd }) {
  const future = day > today;
  const [looking, setLooking] = useState(false);
  const moving = useMotion() && looking;
  const cell = useRef(null);
  useEffect(() => {
    if (!turn) return;
    const box = cell.current.getBoundingClientRect();
    if (box.bottom < 0 || box.top > innerHeight) onTurnEnd(day); // nobody would see it
  }, [turn, day, onTurnEnd]);
  const lived = info && (info.messages || info.journal || info.records || info.tasks_done);
  const agents = Object.entries(info?.agents || {}).sort((a, b) => b[1] - a[1]);
  const busy = art && BUSY[art.status];
  const { onPointerEnter, onPointerLeave, ...rest } = opens('day', day);
  return (
    <div ref={cell} role="gridcell" className={`cal-cell ${future ? 'future' : ''} ${!loaded ? 'loading' : lived ? 'lived' : 'quiet'} ${day === today ? 'today' : ''}`} aria-selected={selected}>
      <button type="button" className="cal-button" disabled={future} {...rest}
        onPointerEnter={() => { setLooking(true); onPointerEnter(); }} onPointerLeave={() => { setLooking(false); onPointerLeave(); }} onFocus={() => setLooking(true)} onBlur={() => setLooking(false)}
        aria-label={`${Number(day.slice(8))}${art?.title ? `, ${art.title}` : ''}${info?.messages ? `, ${info.messages} mesaj` : ', boş gün'}`}>
        {art?.url ? (
          <span className="cal-art">
            <SmallDrawing art={art} playing={moving || turn} round={!moving} onRound={() => onTurnEnd(day)} />
            {art.caption && <span className="cal-caption">{art.caption}</span>}
          </span>
        ) : <span className="cal-art none">{busy && <span className="spinner" />}</span>}
        <span className="cal-body">
          <b className="cal-number">{Number(day.slice(8))}</b>
          <span className="cal-text">
            <span className="cal-title">{art?.title || (busy ? BUSY[art.status] : info?.top_project || '')}</span>
            {(agents.length > 0 || info?.journal || info?.records > 0 || info?.tasks_done > 0) && (
              <span className="cal-meta">
                <span className="cal-agents" title={agents.map(([name, n]) => `${name}: ${num(n)}`).join('\n')}>{agents.slice(0, 4).map(([name, n]) => <i key={name} data-agent={agentKey(name)} style={{ flex: n, background: 'var(--agent)' }} />)}</span>
                {info.journal && <span title={info.mood ? `Günün notu, ${info.mood}` : 'Günün notu var'}><BookOpen aria-hidden="true" /></span>}
                {info.records > 0 && <span title={`${info.records} yeni kayıt`}><Gavel aria-hidden="true" />{info.records}</span>}
                {info.tasks_done > 0 && <span title={`${info.tasks_done} iş bitti`}><CheckCircle2 aria-hidden="true" />{info.tasks_done}</span>}
              </span>
            )}
          </span>
        </span>
      </button>
    </div>
  );
}

/** The month in one paragraph: what happened, where, and with whom. */
function MonthSummary({ data, status }) {
  const c = status?.coverage;
  const t = data?.totals;
  const total = data?.agents?.reduce((sum, [, n]) => sum + n, 0) || 1;
  return (
    <div className="month-summary">
      <p className="month-line">
        {t ? <><b className="tnum">{num(t.messages)}</b> mesaj, <b className="tnum">{num(t.active_days)}</b> dolu gün, <b className="tnum">{num(t.records)}</b> yeni kayıt, <b className="tnum">{num(t.drawn)}</b> çizim.</> : '\u00a0'}
        {data?.projects?.length > 0 && <> En çok {data.projects.slice(0, 4).map(([name, count], i, list) => <React.Fragment key={name}>{i ? (i === list.length - 1 ? ' ve ' : ', ') : ''}<span title={`${num(count)} mesaj`}>{name}</span></React.Fragment>)}.</>}
      </p>
      {data?.agents?.length > 0 && (
        <div className="agent-legend" aria-label="Ajanlara göre mesaj dağılımı">
          {data.agents.slice(0, 6).map(([name, count]) => <Agent key={name} name={name}>{name} <span className="count">%{Math.max(1, Math.round((count / total) * 100))}</span></Agent>)}
        </div>
      )}
      {c?.waiting_for_key && <p className="month-coverage">Çizimler API anahtarını bekliyor. <Link to="/sistem/ayarlar" className="link">Anahtarı gir</Link></p>}
      {status?.running && status?.current && <p className="month-coverage muted">Şu an {status.current} çiziliyor.</p>}
    </div>
  );
}

function YearStrip({ year, month, today }) {
  const { data } = useQuery(at.year(year));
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
            title={`${name}: ${num(info.messages)} mesaj, ${info.active_days || 0} dolu gün, ${info.drawn || 0} çizim`} {...ahead(() => [at.month(key)])} onClick={() => setParams({ ay: key === today.slice(0, 7) ? null : key })}>
            <i style={{ height: `${info.messages ? Math.max(8, (info.messages / max) * 100) : 0}%` }} />
            <span>{name.slice(0, 3)}</span>
          </button>
        );
      })}
    </div>
  );
}

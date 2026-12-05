import React, { useState } from 'react';
import { ArrowUpRight, Maximize2, Brush, Gavel, MessageSquare, ChevronLeft, ChevronRight } from 'lucide-react';
import { useQuery } from '../../lib/store.js';
import { Link, setParams } from '../../lib/router.js';
import { fromDayKey, longDate, weekday, time, num, dayKey, shiftDay } from '../../lib/format.js';
import { Agent, Button, IconButton, Skeleton } from '../../ui/index.jsx';
import { ArtViewer, BUSY, moodLabel } from './DayArt.jsx';

/** The calendar's side panel: one day at a glance without leaving the month. */
export function DayPanel({ day }) {
  const today = dayKey();
  const { data: artData } = useQuery(`day-art/${day}`, `/api/day-art/${day}`, { keepPrevious: false });
  const { data: summary, loading } = useQuery(`day-summary?${day}`, '/api/day-summary', { query: { day }, keepPrevious: false });
  const [viewer, setViewer] = useState(false);
  const art = artData?.art;
  const busy = art && BUSY[art.status];
  const work = summary?.work?.items || [];
  const decisions = summary?.decisions?.items || [];
  const journal = summary?.journal?.items?.[0];
  const go = (d) => setParams({ panel: `day:${d}` });
  return (
    <div className="day-panel">
      <div className="day-panel-nav">
        <IconButton icon={ChevronLeft} label="Önceki gün" onClick={() => go(shiftDay(day, -1))} />
        <div>
          <span className="stamp">{longDate(fromDayKey(day))}</span>
          <span className="muted">{weekday(fromDayKey(day))}</span>
        </div>
        <IconButton icon={ChevronRight} label="Sonraki gün" disabled={day >= today} onClick={() => go(shiftDay(day, 1))} />
      </div>
      {art?.url ? (
        <button type="button" className="day-panel-art" onClick={() => setViewer(true)} aria-label="Çizimi tam ekran aç">
          <img src={art.url} alt={art.caption || art.title} />
          <span className="cover-zoom" aria-hidden="true"><Maximize2 /></span>
        </button>
      ) : (
        <div className="day-panel-art empty"><Brush aria-hidden="true" /><span>{busy || 'Bu gün için çizim yok'}</span></div>
      )}
      {art?.title && (
        <div className="day-panel-story">
          <h2>{art.title}</h2>
          <p>{art.caption}</p>
          {art.mood && <span className="cover-mood">{moodLabel(art.mood)}</span>}
        </div>
      )}
      <dl className="day-panel-stats">
        <div><dt>Mesaj</dt><dd className="tnum">{num(summary?.messages_total || 0)}</dd></div>
        <div><dt>Oturum</dt><dd className="tnum">{num(summary?.work?.total || 0)}</dd></div>
        <div><dt>Karar</dt><dd className="tnum">{num(summary?.decisions?.total || 0)}</dd></div>
      </dl>
      {loading ? <Skeleton rows={3} /> : (
        <>
          {journal && (
            <section className="day-panel-section">
              <span className="label">Günlük{journal.mood ? ` · ${journal.mood}` : ''}</span>
              <p className="day-panel-journal">{journal.body}</p>
            </section>
          )}
          {work.length > 0 && (
            <section className="day-panel-section">
              <span className="label">Çalışmalar</span>
              <div className="list">
                {work.map((w) => (
                  <Link key={`${w.agent}${w.session_id}`} to={`/arsiv/konusma/${w.source.hash}?tur=${w.source.turn_idx}`} className="day-panel-row">
                    <span className="time-col tnum">{time(w.first_at)}</span>
                    <span className="item-main"><span className="item-title">{w.title}</span><span className="item-sub"><Agent name={w.agent} />{w.project ? ` · ${w.project}` : ''} · {w.messages} mesaj</span></span>
                  </Link>
                ))}
              </div>
            </section>
          )}
          {decisions.length > 0 && (
            <section className="day-panel-section">
              <span className="label">Kararlar</span>
              {decisions.map((d) => <p key={d.id} className="day-panel-decision"><Gavel size={13} /> {d.title}</p>)}
            </section>
          )}
          {!work.length && !journal && !decisions.length && <p className="muted"><MessageSquare size={13} /> Bu günde kayıtlı bir iz yok.</p>}
        </>
      )}
      <Link to={day === today ? '/' : `/gun/${day}`} className="btn btn-primary day-panel-open"><ArrowUpRight size={15} /> Günü aç</Link>
      {viewer && <ArtViewer day={day} onClose={() => setViewer(false)} />}
    </div>
  );
}

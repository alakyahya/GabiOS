import React, { useState } from 'react';
import { ArrowUpRight, ChevronLeft, ChevronRight } from 'lucide-react';
import { useQuery } from '../../lib/store.js';
import { at, dayPath, panel } from '../../lib/data.js';
import { Link, setParams, ahead } from '../../lib/router.js';
import { fromDayKey, longDate, weekday, time, num, dayKey, shiftDay } from '../../lib/format.js';
import { Agent, IconButton, Skeleton } from '../../ui/index.jsx';
import { ArtViewer, BUSY, moodLabel } from './DayArt.jsx';
import { LargeDrawing } from './Drawing.jsx';
import { useMotion } from '../../shell/prefs.js';
import { opens } from '../../shell/ui-state.js';

/** The calendar's side panel: one day at a glance without leaving the month. */
export function DayPanel({ day }) {
  const today = dayKey();
  const { data: artData } = useQuery(at.art(day), { keepPrevious: false });
  const { data: summary, loading } = useQuery(at.day(day), { keepPrevious: false });
  const [viewer, setViewer] = useState(false);
  const moving = useMotion();
  const art = artData?.art;
  const busy = art && BUSY[art.status];
  const work = summary?.work?.projects || [];
  const decisions = summary?.decisions?.items || [];
  const journal = summary?.journal?.items?.[0];
  const go = (d) => ({ ...ahead(() => panel('day', d)), onClick: () => setParams({ panel: `day:${d}` }) });
  return (
    <div className="day-panel">
      <div className="day-panel-nav">
        <IconButton icon={ChevronLeft} label="Önceki gün" {...go(shiftDay(day, -1))} />
        <div>
          <strong>{longDate(fromDayKey(day))}</strong>
          <span className="muted">{weekday(fromDayKey(day))}</span>
        </div>
        <IconButton icon={ChevronRight} label="Sonraki gün" disabled={day >= today} {...go(shiftDay(day, 1))} />
      </div>
      {art?.url ? (
        <button type="button" className="day-panel-art" onClick={() => setViewer(true)} aria-label="Çizimi tam ekran aç">
          <LargeDrawing art={art} moving={moving && !viewer} />
        </button>
      ) : (
        <div className="day-panel-art empty">{busy || 'Bu gün için çizim yok'}</div>
      )}
      {art?.title && (
        <div className="day-panel-story">
          <h2>{art.title}</h2>
          <p>{art.caption}</p>
        </div>
      )}
      <p className="day-panel-stats">
        <b className="tnum">{num(summary?.messages_total || 0)}</b> mesaj <b className="tnum">{num(summary?.work?.total || 0)}</b> oturum <b className="tnum">{num(summary?.decisions?.total || 0)}</b> karar{art?.mood ? <span className="muted">{moodLabel(art.mood)}</span> : null}
      </p>
      {loading ? <Skeleton rows={3} /> : (
        <>
          {journal && (
            <section className="day-panel-section">
              <span className="label">Günün notu{journal.mood ? `, ${journal.mood.toLocaleLowerCase('tr-TR')}` : ''}</span>
              <p className="day-panel-journal">{journal.body}</p>
            </section>
          )}
          {work.length > 0 && (
            <section className="day-panel-section">
              <span className="label">Çalışmalar</span>
              {work.map((p) => (
                <div key={p.project || '-'} className="day-panel-project">
                  <h3>{p.project || 'Projesiz'} <span className="count">{num(p.messages)} mesaj</span></h3>
                  {p.items.slice(0, 4).map((w) => (
                    <Link key={w.source.hash} to={`/arsiv/konusma/${w.source.hash}?tur=${w.source.turn_idx}`} className="day-panel-row">
                      <span className="time-col tnum">{time(w.first_at)}</span>
                      <span className="item-main"><span className="item-title">{w.title}</span><span className="item-sub"><Agent name={w.agent} />{w.sessions > 1 ? `, ${num(w.sessions)} kez` : ''}</span></span>
                    </Link>
                  ))}
                  {p.lines_total > 4 && <span className="count">{num(p.lines_total - 4)} başlık daha</span>}
                </div>
              ))}
            </section>
          )}
          {decisions.length > 0 && (
            <section className="day-panel-section">
              <span className="label">Kararlar</span>
              {decisions.map((d) => <button type="button" key={d.id} className="day-panel-decision" {...opens('record', d.id)}>{d.title}</button>)}
            </section>
          )}
          {!work.length && !journal && !decisions.length && <p className="muted">Bu günde kayıtlı bir iz yok.</p>}
        </>
      )}
      <Link to={dayPath(day)} className="btn btn-primary day-panel-open"><ArrowUpRight size={15} /> Günü aç</Link>
      {viewer && <ArtViewer day={day} onClose={() => setViewer(false)} />}
    </div>
  );
}

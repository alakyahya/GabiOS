import React, { useEffect, useRef, useState } from 'react';
import { RefreshCw, Brush, Pause, Play, AlertTriangle, Maximize2, ChevronLeft, ChevronRight, X, ArrowUpRight } from 'lucide-react';
import { useQuery, warm } from '../../lib/store.js';
import { post } from '../../lib/api.js';
import { at, dayPath } from '../../lib/data.js';
import { Link } from '../../lib/router.js';
import { dayKey, shiftDay, fromDayKey, longDate, monthYear, weekday } from '../../lib/format.js';
import { Button, IconButton, useToast } from '../../ui/index.jsx';
import { setPrefs, useMotion } from '../../shell/prefs.js';
import { LargeDrawing, artSrc } from './Drawing.jsx';

export const BUSY = { queued: 'Sırada', planning: 'Opus planlıyor…', drawing: 'Opus çiziyor…' };
const MOOD = { calm: 'sakin', focused: 'odaklı', hopeful: 'umutlu', energetic: 'enerjik', reflective: 'düşünceli', playful: 'oyunbaz',
  tired: 'yorgun', melancholic: 'buruk', curious: 'meraklı', determined: 'kararlı', cozy: 'huzurlu', quiet: 'sessiz', warm: 'sıcak',
  contemplative: 'dalgın', rhythmic: 'ritmik', persistent: 'ısrarcı', industrious: 'çalışkan', steady: 'istikrarlı', nostalgic: 'nostaljik',
  scattered: 'dağınık', productive: 'verimli', busy: 'yoğun', restless: 'huzursuz', serene: 'dingin', joyful: 'neşeli', patient: 'sabırlı' };
export const moodLabel = (mood) => (mood ? MOOD[String(mood).toLowerCase()] || mood : '');

export function MotionButton({ shown = true }) {
  const moving = useMotion();
  if (!shown) return null;
  return <IconButton icon={moving ? Pause : Play} label={moving ? 'Hareketi durdur' : 'Hareketi oynat'} onClick={() => setPrefs({ motion: !moving })} />;
}

function useDrawAction(day) {
  const toast = useToast();
  return async () => {
    try {
      await post(`/api/day-art/${day}/generate`);
      toast('Çizim sıraya alındı; birkaç dakika sürebilir');
    } catch (error) { toast(error.message, { tone: 'error' }); }
  };
}

/** A tear-off calendar page: the whole drawing, and beside it the date on the drawing's own colour. */
export function DayCover({ day, isToday, greeting, lede, nav }) {
  // While another day loads, the previous drawing stays on screen instead of an empty page.
  const { data, refreshing } = useQuery(at.art(day));
  const own = data?.art;
  // Today is drawn after midnight; until then the page keeps the last finished drawing up.
  const last = isToday && !own?.url ? data?.last : null;
  const art = own?.url ? own : last || own;
  const status = data?.status;
  const busy = own && BUSY[own.status];
  const draw = useDrawAction(day);
  const [viewer, setViewer] = useState(false);
  const moving = useMotion();
  const date = fromDayKey(day);
  const reachable = !status || status.available;
  return (
    <section className="cover">
      <div className="cover-art">
        {art?.url ? (
          <button type="button" className="cover-art-button" onClick={() => setViewer(true)} aria-label="Çizimi tam ekran aç">
            <LargeDrawing art={art} moving={moving && !viewer} />
          </button>
        ) : (
          <div className="cover-blank">
            <p>{!data || refreshing ? '' : busy || (!reachable ? 'Claude bağlantısı yok.' : isToday ? 'Bugünün çizimi gün bitince yapılır.' : 'Bu gün henüz çizilmedi.')}</p>
            {data && !refreshing && !busy && <Button icon={Brush} onClick={draw} disabled={!reachable}>Şimdi çiz</Button>}
          </div>
        )}
      </div>
      <div className="leaf">
        {nav}
        <h1 aria-label={`${longDate(date)}, ${weekday(date)}`}>
          <span className="leaf-number">{Number(day.slice(8))}</span>
          <span className="leaf-month">{monthYear(date)}</span>
          <span className="leaf-weekday">{weekday(date)}</span>
        </h1>
        <div className="leaf-note">
          {greeting && <strong>{greeting}</strong>}
          <p>{lede}</p>
        </div>
      </div>
      <div className="cover-story">
        <div>
          <h2>{art?.title || (busy ? 'Çiziliyor' : 'Henüz bir çizim yok')}</h2>
          <p className="cover-caption">{art?.caption || 'Opus o günün işlerinden, kararlarından ve notundan bir sahne kurar ve hareketli olarak çizer.'}</p>
        </div>
        <div className="cover-actions">
          {last && <span className="cover-when long">{longDate(fromDayKey(last.day))} çizimi. {busy ? `Bugünkü: ${busy}` : 'Bugününki gün bitince, gece yarısından sonra gelir.'}</span>}
          {!last && busy && art?.url && <span className="cover-when"><span className="spinner" /> {busy}</span>}
          {!last && art?.mood && <span className="cover-when">{moodLabel(art.mood)}</span>}
          {own?.error && own.status !== 'ready' && <span className="day-art-error"><AlertTriangle size={14} /> {own.error}</span>}
          {last && !busy && <Button size="sm" icon={Brush} onClick={draw} disabled={!reachable}>Bugünü şimdi çiz</Button>}
          <MotionButton shown={art?.animated} />
          {own?.url && !busy && <IconButton icon={RefreshCw} label="Yeniden çiz" onClick={draw} />}
          {art?.url && <IconButton icon={Maximize2} label="Tam ekran" onClick={() => setViewer(true)} />}
        </div>
      </div>
      {viewer && <ArtViewer day={art?.day || day} onClose={() => setViewer(false)} />}
    </section>
  );
}

/** Full-screen drawing with its whole story; arrow keys walk through the days. */
export function ArtViewer({ day: startDay, onClose }) {
  const ref = useRef(null);
  const [day, setDay] = useState(startDay);
  const today = dayKey();
  const moving = useMotion();
  const { data } = useQuery(at.art(day), { keepPrevious: false });
  useEffect(() => { warm([at.art(shiftDay(day, -1)), at.art(shiftDay(day, 1))]); }, [day]);
  const art = data?.art;
  const draw = useDrawAction(day);
  useEffect(() => {
    const dialog = ref.current;
    if (dialog && !dialog.open) dialog.showModal();
  }, []);
  function onKey(event) {
    if (event.key === 'ArrowLeft') { event.preventDefault(); setDay((d) => shiftDay(d, -1)); }
    if (event.key === 'ArrowRight' && day < today) { event.preventDefault(); setDay((d) => shiftDay(d, 1)); }
  }
  return (
    <dialog ref={ref} className="viewer" aria-label="Günün çizimi" onKeyDown={onKey}
      onCancel={(e) => { e.preventDefault(); onClose(); }}
      onMouseDown={(e) => { if (e.target === ref.current) onClose(); }}>
      <div className="viewer-stage">
        <IconButton icon={ChevronLeft} label="Önceki gün (←)" className="viewer-nav prev" onClick={() => setDay((d) => shiftDay(d, -1))} />
        {art?.url ? <img src={artSrc(art, moving)} alt={art.caption || art.title} /> : (
          <div className="viewer-empty">
            <Brush aria-hidden="true" />
            <span>{art && BUSY[art.status] ? BUSY[art.status] : 'Bu gün için çizim yok.'}</span>
            {!(art && BUSY[art.status]) && <Button size="sm" onClick={draw}>Şimdi çiz</Button>}
          </div>
        )}
        <IconButton icon={ChevronRight} label="Sonraki gün (→)" className="viewer-nav next" disabled={day >= today} onClick={() => setDay((d) => shiftDay(d, 1))} />
      </div>
      <aside className="viewer-side">
        <div className="viewer-head">
          <strong>{longDate(fromDayKey(day))}, {weekday(fromDayKey(day))}</strong>
          <IconButton icon={X} label="Kapat (Esc)" onClick={onClose} />
        </div>
        <h2>{art?.title || '—'}</h2>
        <p className="viewer-caption">{art?.caption || ''}</p>
        <dl className="viewer-meta">
          {art?.mood && <><dt>Ruh hâli</dt><dd>{moodLabel(art.mood)}</dd></>}
          {art?.palette?.length > 0 && <><dt>Palet</dt><dd className="swatches big">{art.palette.map((c) => <i key={c} style={{ background: c }} title={c} />)}</dd></>}
          {art?.models && <><dt>Çizen</dt><dd className="mono">{art.models}</dd></>}
        </dl>
        <div className="viewer-actions">
          <Link to={dayPath(day)} className="btn" onClick={onClose}><ArrowUpRight size={15} /> Günü aç</Link>
          {art?.url && <Button variant="quiet" icon={RefreshCw} onClick={draw}>Yeniden çiz</Button>}
          <MotionButton shown={art?.animated} />
        </div>
        <p className="muted viewer-hint">Sağ ve sol ok tuşlarıyla günler arasında gezebilirsin.</p>
      </aside>
    </dialog>
  );
}

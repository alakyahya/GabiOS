import React, { useEffect, useRef, useState } from 'react';
import { RefreshCw, Brush, AlertTriangle, Maximize2, ChevronLeft, ChevronRight, X, ArrowUpRight } from 'lucide-react';
import { useQuery, invalidate } from '../../lib/store.js';
import { post } from '../../lib/api.js';
import { Link } from '../../lib/router.js';
import { dayKey, shiftDay, fromDayKey, longDate, weekday } from '../../lib/format.js';
import { Button, IconButton, useToast } from '../../ui/index.jsx';

export const BUSY = { queued: 'Sırada', planning: 'Haiku planlıyor…', drawing: 'Sonnet çiziyor…' };
const MOOD = { calm: 'sakin', focused: 'odaklı', hopeful: 'umutlu', energetic: 'enerjik', reflective: 'düşünceli', playful: 'oyunbaz',
  tired: 'yorgun', melancholic: 'buruk', curious: 'meraklı', determined: 'kararlı', cozy: 'huzurlu', quiet: 'sessiz', warm: 'sıcak',
  contemplative: 'dalgın', rhythmic: 'ritmik', persistent: 'ısrarcı', industrious: 'çalışkan', steady: 'istikrarlı', nostalgic: 'nostaljik',
  scattered: 'dağınık', productive: 'verimli', busy: 'yoğun', restless: 'huzursuz', serene: 'dingin', joyful: 'neşeli', patient: 'sabırlı' };
export const moodLabel = (mood) => (mood ? MOOD[String(mood).toLowerCase()] || mood : '');

function useDrawAction(day) {
  const toast = useToast();
  return async () => {
    try {
      await post(`/api/day-art/${day}/generate`);
      invalidate('day-art');
      invalidate('v3/month');
      toast('Çizim sıraya alındı; birkaç dakika sürebilir');
    } catch (error) { toast(error.message, { tone: 'error' }); }
  };
}

/** The day's cover: the illustration large on the left, the day and the drawing's story on the right. */
export function DayCover({ day, isToday, title, lede, nav }) {
  const { data } = useQuery(`day-art/${day}`, `/api/day-art/${day}`);
  const art = data?.art;
  const status = data?.status;
  const busy = art && BUSY[art.status];
  const draw = useDrawAction(day);
  const [viewer, setViewer] = useState(false);
  const palette = art?.palette?.length ? { '--art-a': art.palette[0], '--art-b': art.palette[1] || art.palette[0], '--art-c': art.palette[2] || art.palette[0] } : undefined;
  return (
    <section className={`cover ${art?.url ? '' : 'cover-empty'}`} style={palette}>
      <div className="cover-art">
        {art?.url ? (
          <button type="button" className="cover-art-button" onClick={() => setViewer(true)} aria-label="Çizimi tam ekran aç">
            <img src={art.url} alt={art.caption || art.title} width="1200" height="800" />
            <span className="cover-zoom" aria-hidden="true"><Maximize2 /></span>
          </button>
        ) : (
          <div className="cover-placeholder">
            {busy ? <span className="spinner" /> : <Brush aria-hidden="true" />}
            <span>{busy || (status && !status.available ? 'Claude bağlantısı yok' : isToday ? 'Bugünün çizimi gün bitince, gece 00:00’da yapılır' : 'Bu gün henüz çizilmedi')}</span>
            {!busy && <Button size="sm" icon={Brush} onClick={draw} disabled={status && !status.available}>Şimdi çiz</Button>}
          </div>
        )}
        {busy && art?.url && <span className="cover-busy"><span className="spinner" /> {busy}</span>}
      </div>
      <div className="cover-text">
        {nav}
        <h1 className="today-title">{title}</h1>
        <p className="today-lede">{lede}</p>
        <div className="cover-story">
          <span className="label">Günün çizimi</span>
          <h2>{art?.title || (busy ? 'Çiziliyor' : 'Henüz bir çizim yok')}</h2>
          <p className="cover-caption">{art?.caption || 'Claude Haiku o günün işlerinden, kararlarından ve notundan bir sahne planlar; Claude Sonnet çizer. Her dolu gün için bir kare.'}</p>
          {art?.error && art.status !== 'ready' && <p className="day-art-error"><AlertTriangle size={12} /> {art.error}</p>}
          <div className="cover-actions">
            {art?.mood && <span className="cover-mood">{moodLabel(art.mood)}</span>}
            {art?.palette?.length > 0 && <span className="swatches" aria-label="Renk paleti">{art.palette.map((c) => <i key={c} style={{ background: c }} />)}</span>}
            <span className="grow" />
            {art?.url && <Button size="sm" variant="quiet" icon={Maximize2} onClick={() => setViewer(true)}>Büyüt</Button>}
            {art?.url && !busy && <IconButton icon={RefreshCw} label="Yeniden çiz" onClick={draw} />}
          </div>
        </div>
      </div>
      {viewer && <ArtViewer day={day} onClose={() => setViewer(false)} />}
    </section>
  );
}

/** Full-screen drawing with its whole story; arrow keys walk through the days. */
export function ArtViewer({ day: startDay, onClose }) {
  const ref = useRef(null);
  const [day, setDay] = useState(startDay);
  const today = dayKey();
  const { data } = useQuery(`day-art/${day}`, `/api/day-art/${day}`, { keepPrevious: false });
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
        {art?.url ? <img src={art.url} alt={art.caption || art.title} /> : (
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
          <span className="stamp">{longDate(fromDayKey(day))} · {weekday(fromDayKey(day))}</span>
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
          <Link to={day === today ? '/' : `/gun/${day}`} className="btn" onClick={onClose}><ArrowUpRight size={15} /> Günü aç</Link>
          {art?.url && <Button variant="quiet" icon={RefreshCw} onClick={draw}>Yeniden çiz</Button>}
        </div>
        <p className="muted viewer-hint">← → günler arasında gezer · Esc kapatır</p>
      </aside>
    </dialog>
  );
}

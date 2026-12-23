import React, { useEffect, useRef, useSyncExternalStore } from 'react';

/** The SVG's address: still when it has no motion to show or motion is off. */
export const artSrc = (art, moving) => (art.animated && !moving ? `${art.url}&still=1` : art.url);
/** The lightest still picture there is. */
export const stillSrc = (art) => art.still || artSrc(art, false);

// ---- resting ----------------------------------------------------------------
// Films rest when nobody seems to be looking: half a minute after the window lost its focus, five minutes after the last input.
let awake = true;
let timer = 0;
let stirred = 0;
const listeners = new Set();
function set(value) {
  if (awake === value) return;
  awake = value;
  for (const listener of listeners) listener();
}
function stir() {
  stirred = Date.now();
  clearTimeout(timer);
  timer = setTimeout(() => set(false), document.hasFocus() ? 300_000 : 30_000);
  set(true);
}
const nudge = () => { if (!awake || Date.now() - stirred > 5000) stir(); };
for (const type of ['focus', 'blur']) window.addEventListener(type, stir);
for (const type of ['pointermove', 'pointerdown', 'keydown', 'wheel', 'touchstart']) window.addEventListener(type, nudge, { passive: true });
stir();
const subscribe = (listener) => { listeners.add(listener); return () => listeners.delete(listener); };
const useAwake = () => useSyncExternalStore(subscribe, () => awake);

/** Every film ends where it began, so it can run in circles, and a single round ends on the still beneath it. */
function Film({ src, poster, round, onRound }) {
  const ref = useRef(null);
  const watched = useAwake();
  useEffect(() => {
    const video = ref.current;
    if (watched) video.play().catch(() => {}); // refused only while the page is hidden; becoming visible starts it again
    else video.pause();
  }, [watched, src]);
  return <video ref={ref} className="drawing-film" src={src} poster={poster} autoPlay muted playsInline loop={!round} onEnded={onRound} onError={onRound} disablePictureInPicture tabIndex={-1} aria-hidden="true" />;
}

/** The drawing at full size, for the day's page. Until its film exists the SVG itself moves. */
export function LargeDrawing({ art, moving }) {
  const watched = useAwake();
  const label = art.caption || art.title;
  if (moving && art.film) return <span className="drawing" role="img" aria-label={label}><Film key={art.film} src={art.film} poster={art.still} /></span>;
  return <span className="drawing"><img src={artSrc(art, moving && watched)} alt={label} width="1200" height="800" /></span>;
}

/** The drawing in a small place: a still that can come alive, in circles or for one `round`. */
export function SmallDrawing({ art, playing, round, onRound }) {
  return (
    <span className="drawing">
      <img src={stillSrc(art)} alt="" loading="lazy" decoding="async" width="480" height="320" />
      {playing && art.mini && <Film key={art.mini} src={art.mini} poster={art.still} round={round} onRound={onRound} />}
      {playing && !art.mini && art.animated && !round && <img src={art.url} alt="" />}
    </span>
  );
}

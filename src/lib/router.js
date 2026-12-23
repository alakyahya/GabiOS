// History-API router. Routes are plain paths so every screen and record has a real URL. A new screen is shown together with
// its data; when that takes longer than a moment, the screen comes first.
import { useSyncExternalStore, createElement } from 'react';
import { screen } from './data.js';
import { ready, warm } from './store.js';

const WAIT = 200;
const listeners = new Set();
let current = readLocation();
let turn = 0;

function readLocation() {
  return { path: decodeURI(location.pathname) || '/', search: new URLSearchParams(location.search) };
}
const scroller = () => document.querySelector('.main');

async function arrive(top, whole = true) {
  turn += 1;
  const mine = turn;
  const next = readLocation();
  const answers = whole && ready(screen(next.path, next.search), WAIT);
  if (answers) await answers;
  if (mine !== turn) return; // somebody went on meanwhile
  current = next;
  for (const listener of listeners) listener();
  if (top !== undefined) queueMicrotask(() => scroller()?.scrollTo({ top })); // React has drawn the new screen by then
}

window.addEventListener('popstate', () => arrive(history.state?.top ?? 0));

export function navigate(to, { replace = false, keepScroll = false, whole = true } = {}) {
  const url = new URL(to, location.origin);
  const address = url.pathname + url.search;
  if (address === location.pathname + location.search) return;
  if (replace) history.replaceState(history.state, '', address);
  else {
    history.replaceState({ top: scroller()?.scrollTop || 0 }, ''); // coming back finds the same place
    history.pushState(null, '', address);
  }
  arrive(keepScroll ? undefined : 0, whole);
}

/** Update query parameters of the current URL without adding history entries. */
export function setParams(values) {
  const params = new URLSearchParams(location.search);
  for (const [key, value] of Object.entries(values)) {
    if (value === undefined || value === null || value === '' || value === false) params.delete(key);
    else params.set(key, value);
  }
  const query = params.toString();
  // A panel and a month open with their data; a filter follows the hand at once.
  navigate(location.pathname + (query ? `?${query}` : ''), { replace: true, keepScroll: true, whole: 'panel' in values || 'ay' in values });
}

export function useLocation() {
  return useSyncExternalStore((listener) => {
    listeners.add(listener);
    return () => listeners.delete(listener);
  }, () => current);
}

let lingering = 0;
/** For everything that leads somewhere: when the pointer rests on it, the answers behind it are fetched before the click. */
export function ahead(answers) {
  const get = () => warm(answers());
  return {
    onPointerEnter: () => { clearTimeout(lingering); lingering = setTimeout(get, 60); },
    onPointerLeave: () => clearTimeout(lingering),
    onPointerDown: get,
  };
}

/** The answers behind a link. */
export function behind(to) {
  const url = new URL(to, location.origin);
  return screen(decodeURI(url.pathname), url.searchParams);
}

export function Link({ to, children, className, onClick, ...rest }) {
  return createElement('a', {
    href: to,
    className,
    ...ahead(() => behind(to)),
    ...rest,
    onClick(event) {
      onClick?.(event);
      if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      navigate(to);
    },
  }, children);
}

// History-API router. Routes are plain paths so every screen and record has a real URL.
import { useSyncExternalStore, createElement } from 'react';

const listeners = new Set();
let current = readLocation();

function readLocation() {
  return { path: decodeURI(location.pathname) || '/', search: new URLSearchParams(location.search) };
}

function notify() {
  current = readLocation();
  for (const listener of listeners) listener();
}

window.addEventListener('popstate', notify);

export function navigate(to, { replace = false, keepScroll = false } = {}) {
  const url = new URL(to, location.origin);
  if (url.pathname + url.search === location.pathname + location.search) return;
  history[replace ? 'replaceState' : 'pushState'](null, '', url.pathname + url.search);
  notify();
  if (!keepScroll) document.querySelector('.main-scroll')?.scrollTo({ top: 0 });
}

/** Update query parameters of the current URL without adding history entries. */
export function setParams(values) {
  const params = new URLSearchParams(location.search);
  for (const [key, value] of Object.entries(values)) {
    if (value === undefined || value === null || value === '' || value === false) params.delete(key);
    else params.set(key, value);
  }
  const query = params.toString();
  navigate(location.pathname + (query ? `?${query}` : ''), { replace: true, keepScroll: true });
}

export function useLocation() {
  return useSyncExternalStore((listener) => {
    listeners.add(listener);
    return () => listeners.delete(listener);
  }, () => current);
}

/** match('/projeler/:id', '/projeler/abc') -> { id: 'abc' } */
export function match(pattern, path) {
  const a = pattern.split('/').filter(Boolean);
  const b = path.split('/').filter(Boolean);
  if (a.length !== b.length && !pattern.endsWith('*')) return null;
  const params = {};
  for (let i = 0; i < a.length; i += 1) {
    if (a[i] === '*') return params;
    if (a[i].startsWith(':')) params[a[i].slice(1)] = b[i];
    else if (a[i] !== b[i]) return null;
  }
  return params;
}

export function Link({ to, children, className, onClick, ...rest }) {
  return createElement('a', {
    href: to,
    className,
    ...rest,
    onClick(event) {
      onClick?.(event);
      if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      navigate(to);
    },
  }, children);
}

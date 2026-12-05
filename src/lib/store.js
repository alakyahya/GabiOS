// Tiny query cache. Data refreshes when the service announces a new revision over SSE;
// nothing polls. Status events (scan progress) never trigger refetches.
import { useEffect, useRef, useState, useSyncExternalStore, useCallback } from 'react';
import { api } from './api.js';

const cache = new Map(); // key -> { data, error, promise, at, listeners:Set }
const live = { revision: null, status: null, connected: false, listeners: new Set() };

function entry(key) {
  if (!cache.has(key)) cache.set(key, { data: undefined, error: null, promise: null, at: 0, listeners: new Set(), stale: true });
  return cache.get(key);
}

function emit(item) {
  for (const listener of item.listeners) listener();
}

export function fetchQuery(key, loader, { force = false } = {}) {
  const item = entry(key);
  if (item.promise && !force) return item.promise;
  const controller = new AbortController();
  item.controller?.abort();
  item.controller = controller;
  item.promise = loader(controller.signal)
    .then((data) => {
      item.data = data;
      item.error = null;
      item.at = Date.now();
      item.stale = false;
      return data;
    })
    .catch((error) => {
      if (error?.name !== 'AbortError') item.error = error;
      throw error;
    })
    .finally(() => {
      if (item.controller === controller) item.promise = null;
      emit(item);
    });
  emit(item);
  return item.promise;
}

export function invalidate(prefix = '') {
  for (const [key, item] of cache) {
    if (!key.startsWith(prefix)) continue;
    item.stale = true;
    if (item.listeners.size && item.loader) fetchQuery(key, item.loader, { force: true }).catch(() => {});
  }
}

export function setQueryData(key, updater) {
  const item = entry(key);
  item.data = typeof updater === 'function' ? updater(item.data) : updater;
  emit(item);
}

/** useQuery('records?status=x', () => api(...)) — key must encode every parameter. */
export function useQuery(key, path, options = {}) {
  const { query, enabled = true, keepPrevious = true } = options;
  const loader = useCallback((signal) => (typeof path === 'function' ? path(signal) : api(path, { query, signal })), [key]); // eslint-disable-line
  const [, force] = useState(0);
  const previous = useRef(undefined);
  const item = key ? entry(key) : null;
  if (item) item.loader = loader;

  useEffect(() => {
    if (!item || !enabled) return undefined;
    const listener = () => force((n) => n + 1);
    item.listeners.add(listener);
    if (item.stale && !item.promise) fetchQuery(key, loader).catch(() => {});
    return () => item.listeners.delete(listener);
  }, [key, enabled]); // eslint-disable-line

  const data = item?.data;
  if (data !== undefined) previous.current = data;
  return {
    data: data !== undefined ? data : keepPrevious ? previous.current : undefined,
    error: item?.error || null,
    // Nothing to show yet and no error: the first render before the fetch starts counts as loading.
    loading: Boolean(key) && enabled && data === undefined && !item?.error && previous.current === undefined,
    refreshing: Boolean(item?.promise),
    reload: () => (key ? fetchQuery(key, loader, { force: true }) : Promise.resolve()),
  };
}

// ---- live connection --------------------------------------------------------
let source = null;
let refreshTimer = null;
let retry = 1000;

function liveEmit() {
  for (const listener of live.listeners) listener();
}

export function connectLive() {
  if (source) return;
  source = new EventSource('/api/events');
  source.addEventListener('open', () => {
    live.connected = true;
    retry = 1000;
    liveEmit();
  });
  source.addEventListener('update', (event) => {
    const { revision } = JSON.parse(event.data);
    const changed = live.revision !== null && revision !== live.revision;
    live.revision = revision;
    if (changed) {
      // Several writes often land together; refresh once after they settle.
      clearTimeout(refreshTimer);
      refreshTimer = setTimeout(() => invalidate(''), 700);
    }
    liveEmit();
  });
  source.addEventListener('status', (event) => {
    live.status = JSON.parse(event.data);
    liveEmit();
  });
  source.addEventListener('error', () => {
    live.connected = false;
    liveEmit();
    source.close();
    source = null;
    setTimeout(connectLive, retry);
    retry = Math.min(retry * 2, 15000);
  });
}

const liveSnapshot = () => live;
let liveVersion = 0;
let liveCopy = { ...live };
export function useLive() {
  return useSyncExternalStore(
    (listener) => {
      const wrapped = () => {
        liveVersion += 1;
        liveCopy = { ...live, version: liveVersion };
        listener();
      };
      live.listeners.add(wrapped);
      return () => live.listeners.delete(wrapped);
    },
    () => liveCopy,
  );
}
export { liveSnapshot };

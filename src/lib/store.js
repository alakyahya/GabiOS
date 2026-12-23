// What the page knows. Every answer is kept under its address, together with the change counts it was built from. The service
// tells over one open connection which counts moved, so nothing polls and a change costs only the answers that rest on it.
import { useCallback, useRef, useSyncExternalStore } from 'react';
import { ApiError, messageFrom, whenMoved } from './api.js';
import { together } from './data.js';

const NOTHING = Object.freeze({ data: undefined, error: null });
const KEEP = 30e6; // characters
const kept = new Map(); // address -> { shown: {data, error}, etag, built, at, size, asking, watchers }
const counts = { born: 0, versions: {} };

function entry(address) {
  let item = kept.get(address);
  if (!item) kept.set(address, item = { shown: NOTHING, etag: '', built: null, at: 0, size: 0, asking: false, watchers: new Set() });
  return item;
}

/** Forget the answers nobody looks at once there are too many, the oldest first. */
function tidy() {
  let size = 0;
  for (const item of kept.values()) size += item.size;
  for (const [address, item] of kept) {
    if (size <= KEEP) return;
    if (item.watchers.size || item.asking) continue;
    kept.delete(address);
    size -= item.size;
  }
}

function show(item, data, error = null) {
  item.shown = { data, error };
  for (const watcher of [...item.watchers]) watcher();
}

/** Older than the data behind it. An answer without counts is asked again when it is opened later. */
function old(item, opening = false) {
  if (item.shown === NOTHING || item.shown.error) return true;
  if (!item.built) return opening && Date.now() - item.at > 5000;
  return Object.entries(item.built).some(([name, count]) => (counts.versions[name] ?? counts.born) > count);
}

// ---- asking -----------------------------------------------------------------
let waiting = [];

/** Ask for these answers; everything asked for in the same moment travels as one request. */
export function ask(addresses) {
  for (const address of addresses) {
    const item = entry(address);
    if (item.asking) continue;
    item.asking = true;
    if (!waiting.length) queueMicrotask(send);
    waiting.push(address);
  }
}
/** Ask only for what is missing or out of date: for a screen somebody is about to open. */
export const warm = (addresses) => ask(addresses.filter((address) => old(entry(address), true)));

function send() {
  const wanted = waiting;
  waiting = [];
  for (let i = 0; i < wanted.length; i += 40) {
    const some = wanted.slice(i, i + 40);
    receive(some, fetch(together(some.map((address) => { const { etag } = entry(address); return etag ? `${address}#${etag}` : address; })), { signal: AbortSignal.timeout(30000) }));
  }
}

/** Read the lines of an answer to /api/answers as they come. */
async function receive(addresses, request) {
  let problem = new ApiError('Yerel servis yanıtı yarıda kesti.', 0);
  try {
    const response = await request;
    if (!response.ok) throw new ApiError(messageFrom(await response.json().catch(() => null), response.status), response.status);
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    let rest = '';
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      const lines = (rest + value).split('\n');
      rest = lines.pop();
      for (const line of lines) if (line) take(JSON.parse(line), line.length);
    }
    tidy();
  } catch (error) {
    problem = error instanceof ApiError ? error : new ApiError(error?.name === 'TimeoutError'
      ? 'Yerel servis zamanında yanıt vermedi. Tarama sürüyor olabilir; biraz sonra tekrar deneyin.'
      : 'Yerel servise ulaşılamıyor. baslat.bat ile servisi başlatın.', 0);
  }
  for (const address of addresses) {
    const item = kept.get(address);
    if (!item?.asking) continue;
    item.asking = false;
    show(item, item.shown.data, problem);
  }
}

function take({ address, etag, built, data, same, error, status }, size) {
  const item = entry(address);
  item.asking = false;
  item.at = Date.now();
  if (!same) item.size = size;
  if (error !== undefined) { show(item, undefined, new ApiError(messageFrom(error, status), status, error)); return; }
  item.built = built;
  if (!same) { item.etag = etag; show(item, data); } else if (item.shown.error) show(item, item.shown.data);
  if (item.watchers.size && old(item)) later(); // it changed again while this answer was under way
}

/** Resolves when all of these have an answer, at the latest after `limit` ms; null when there is nothing to wait for. */
export function ready(addresses, limit) {
  warm(addresses);
  const missing = new Set(addresses.filter((address) => entry(address).shown === NOTHING));
  if (!missing.size) return null;
  return new Promise((resolve) => {
    const watchers = new Map([...missing].map((address) => [address, () => { missing.delete(address); if (!missing.size) finish(); }]));
    const timer = setTimeout(finish, limit);
    function finish() {
      clearTimeout(timer);
      for (const [address, watcher] of watchers) entry(address).watchers.delete(watcher);
      resolve();
    }
    for (const [address, watcher] of watchers) entry(address).watchers.add(watcher);
  });
}

/** The request the page's head already made (src/first.js). */
export function adopt(addresses, request) {
  for (const address of addresses) entry(address).asking = true;
  receive(addresses, request);
}

/** Show a change before the service confirms it. The answer that follows the write replaces it; after a refusal, call `reload`. */
export function setQueryData(address, updater) {
  const item = entry(address);
  if (item.shown.data === undefined) return;
  item.etag = '';
  show(item, updater(item.shown.data));
}
export const reload = (address) => ask([address]);

/** An answer as a component uses it. While another address loads, the previous answer stays (unless keepPrevious is off). */
export function useQuery(address, { keepPrevious = true } = {}) {
  const watch = useCallback((watcher) => {
    if (!address) return () => {};
    const item = entry(address);
    item.watchers.add(watcher);
    warm([address]);
    return () => item.watchers.delete(watcher);
  }, [address]);
  const shown = useSyncExternalStore(watch, () => (address ? kept.get(address)?.shown || NOTHING : NOTHING));
  const previous = useRef(undefined);
  if (shown.data !== undefined) previous.current = shown.data;
  const data = shown.data ?? (keepPrevious ? previous.current : undefined);
  const pending = Boolean(address) && shown === NOTHING;
  return { data, error: shown.error, loading: pending && data === undefined, refreshing: pending, reload: () => address && ask([address]) };
}

// ---- hearing about changes --------------------------------------------------
let missed = false;
let last = 0;
let timer = 0;
const later = () => { timer ||= setTimeout(refresh, 1000); };

function refresh() {
  clearTimeout(timer);
  timer = 0;
  missed = document.hidden; // a tab in the background catches up when somebody looks at it again
  if (missed) return;
  last = Date.now();
  ask([...kept].filter(([, item]) => item.watchers.size && old(item)).map(([address]) => address));
}
document.addEventListener('visibilitychange', () => { if (missed && !document.hidden) refresh(); });

/** New change counts, from the open connection or from the reply to a write of this page. */
export function heard(versions, born = counts.born, own = false) {
  if (born > counts.born) { counts.born = born; counts.versions = {}; }
  for (const [name, count] of Object.entries(versions)) counts.versions[name] = Math.max(count, counts.versions[name] ?? 0);
  // A scan writes many times in a row; the page follows it once a second.
  if (own || Date.now() - last > 1000) refresh();
  else later();
}

whenMoved((versions) => heard(versions, counts.born, true));

let live = { lost: false, status: null };
const listeners = new Set();
function setLive(change) {
  live = { ...live, ...change };
  for (const listener of listeners) listener();
}
let retry = 1000;

export function connectLive() {
  const source = new EventSource('/api/events');
  source.addEventListener('open', () => { retry = 1000; setLive({ lost: false }); });
  source.addEventListener('data', (event) => { const { born, versions } = JSON.parse(event.data); heard(versions, born); });
  source.addEventListener('status', (event) => setLive({ status: JSON.parse(event.data) }));
  source.addEventListener('error', () => {
    source.close();
    setLive({ lost: true });
    setTimeout(connectLive, retry);
    retry = Math.min(retry * 2, 15000);
  });
}

const subscribe = (listener) => { listeners.add(listener); return () => listeners.delete(listener); };
export const useLive = () => useSyncExternalStore(subscribe, () => live);

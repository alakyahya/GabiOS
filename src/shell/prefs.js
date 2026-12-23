// Per-device interface preferences (theme, density). Data never lives here.
import { useSyncExternalStore } from 'react';

const KEY = 'gabios.prefs';
const listeners = new Set();
let prefs = read();

function read() {
  try {
    return { theme: 'system', density: 'comfortable', pinnedProjects: [], ...JSON.parse(localStorage.getItem(KEY) || '{}') };
  } catch {
    return { theme: 'system', density: 'comfortable', pinnedProjects: [] };
  }
}

export function applyPrefs(value = prefs) {
  const root = document.documentElement;
  if (value.theme === 'system') root.removeAttribute('data-theme');
  else root.setAttribute('data-theme', value.theme);
  root.setAttribute('data-density', value.density);
}

export function setPrefs(patch) {
  prefs = { ...prefs, ...(typeof patch === 'function' ? patch(prefs) : patch) };
  try { localStorage.setItem(KEY, JSON.stringify(prefs)); } catch { /* private mode: keep in memory */ }
  applyPrefs();
  for (const listener of listeners) listener();
}

export function usePrefs() {
  return useSyncExternalStore((listener) => {
    listeners.add(listener);
    return () => listeners.delete(listener);
  }, () => prefs);
}

/** Drawings move unless the person paused them here or asked the system for less motion. */
export function useMotion() {
  const prefs = usePrefs();
  return prefs.motion ?? !matchMedia('(prefers-reduced-motion: reduce)').matches;
}

export function effectiveTheme(value = prefs.theme) {
  if (value !== 'system') return value;
  return matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}

// Global overlay state: command palette and the composer used for every "new ..." action.
import { useSyncExternalStore } from 'react';
import { setParams, ahead } from '../lib/router.js';
import { panel } from '../lib/data.js';
import { panelParam } from './nav.js';

const listeners = new Set();
let state = { palette: false, composer: null };

function set(patch) {
  state = { ...state, ...patch };
  for (const listener of listeners) listener();
}

export const openPalette = () => set({ palette: true });
export const closePalette = () => set({ palette: false });
/** type: 'record' | 'task' | 'project' | 'person' | 'journal'; preset fills the form. */
export const openComposer = (type, preset = {}) => set({ composer: { type, preset }, palette: false });
export const closeComposer = () => set({ composer: null });

export function openPanel(type, id) {
  setParams({ panel: panelParam(type, id) });
}
/** Props for a control that opens a panel; what the panel shows is fetched while the pointer rests on the control. */
export const opens = (type, id) => ({ ...ahead(() => panel(type, id)), onClick: () => openPanel(type, id) });
export function closePanel() {
  setParams({ panel: null });
}

export function useUi() {
  return useSyncExternalStore((listener) => {
    listeners.add(listener);
    return () => listeners.delete(listener);
  }, () => state);
}

import { Sun, CalendarDays, FolderKanban, Library, Archive, Activity } from 'lucide-react';

// Six areas. Everything else is a tab, a filter or a panel inside one of them.
export const AREAS = [
  { key: 'today', path: '/', label: 'Bugün', icon: Sun, match: (p) => p === '/' || p.startsWith('/gun/') },
  { key: 'calendar', path: '/takvim', label: 'Takvim', icon: CalendarDays, match: (p) => p.startsWith('/takvim') },
  { key: 'projects', path: '/projeler', label: 'Projeler', icon: FolderKanban, match: (p) => p.startsWith('/projeler') },
  { key: 'memory', path: '/hafiza', label: 'Hafıza', icon: Library, match: (p) => p.startsWith('/hafiza') },
  { key: 'archive', path: '/arsiv', label: 'Arşiv', icon: Archive, match: (p) => p.startsWith('/arsiv') },
  { key: 'system', path: '/sistem', label: 'Sistem', icon: Activity, match: (p) => p.startsWith('/sistem') },
];

export const areaFor = (path) => AREAS.find((a) => a.match(path)) || AREAS[0];

export const panelParam = (type, id) => `${type}:${id}`;
export function parsePanel(value) {
  if (!value) return null;
  const index = value.indexOf(':');
  if (index < 0) return null;
  return { type: value.slice(0, index), id: value.slice(index + 1) };
}

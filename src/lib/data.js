// Where every answer lives, and which answers each screen opens with. A screen's answers are asked for in one request before
// it is drawn; the same table makes the very first request of a visit, while the scripts are still loading (src/first.js).
import { dayKey, weekOf } from './format.js';
import { match } from './match.js';

/** Equal questions always have equal addresses: empty values are left out, the rest keep their order. */
export function address(path, query = {}) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) if (value !== undefined && value !== null && value !== '' && value !== false) params.set(key, value);
  const text = params.toString();
  return text ? `${path}?${text}` : path;
}

/** One request for many answers. 'address#tag' says which version of an answer the page already has. */
export const together = (wanted) => `/api/answers?${wanted.map((one) => `for=${encodeURIComponent(one)}`).join('&')}`;

const id = encodeURIComponent;
export const at = {
  overview: '/api/v3/overview',
  workspace: '/api/v2/workspace',
  projects: '/api/v2/projects',
  projectStats: '/api/v3/projects',
  projectReading: '/api/v3/projects/reading',
  people: '/api/v2/people',
  archived: '/api/v2/archive',
  relationships: '/api/v2/relationships',
  agents: '/api/v2/agent-activity',
  health: '/api/v2/memory-health',
  steward: '/api/steward',
  storage: '/api/v3/storage',
  sources: address('/api/v3/sources', { limit: 200 }),
  claude: '/api/v3/claude',
  drawing: '/api/day-art/status',
  recent: address('/api/conversation-list', { limit: 30 }),
  project: (key) => `/api/v2/projects/${id(key)}`,
  task: (key) => `/api/v2/tasks/${id(key)}`,
  person: (key) => `/api/v2/people/${id(key)}`,
  record: (key) => `/api/v3/records/${id(key)}`,
  revisions: (key) => `/api/v2/memory/${id(key)}/revisions`,
  revision: (key, number) => `/api/v2/memory/${id(key)}/revisions/${number}`,
  records: (query) => address('/api/v3/records', query),
  triage: (limit) => address('/api/v3/triage', { limit }),
  search: (q) => address('/api/v2/search', { q, limit: 24 }),
  conversations: (query) => address('/api/conversation-list', { ...query, collapse: true }),
  /** The others behind one entry of that list: orders of the same kind on the same day. */
  alike: (query, hash) => address('/api/conversation-list', { ...query, limit: 2000, like: hash }),
  conversation: (hash) => `/api/conversations/${hash}`,
  files: (query) => address('/api/file-catalog', { ...query, limit: 50 }),
  file: (path, chunk) => address('/api/file-content', { path, chunk }),
  day: (day) => address('/api/day-summary', { day }),
  messages: (day) => address('/api/calendar', { month: day.slice(0, 7), day, limit: 80 }),
  counts: (month) => address('/api/calendar', { month }),
  cover: (day) => `/api/day-covers/${day}`,
  art: (day) => `/api/day-art/${day}`,
  arts: (month) => address('/api/day-art', { month }),
  month: (month) => address('/api/v3/month', { month }),
  year: (year) => address('/api/v3/year', { year }),
};
export const INBOX = at.records({ status: 'İncelemede', limit: 200 });
export const ATLAS = at.records({ limit: 1000 });
export const ARCHIVED_RECORDS = at.records({ lifecycle: 'archived', limit: 200 });

/** The filters the record list reads from the page's address. */
export const recordFilters = (search) => ({
  q: search.get('q') || '', status: search.get('durum') || '', kind: search.get('tur') || '', project: search.get('proje') || '',
  lifecycle: search.get('yasam') || 'current', pinned: search.get('sabit') === '1', sort: search.get('sirala') || 'updated',
});
export const conversationFilters = (search) => ({ agent: search.get('ajan') || '', project: search.get('proje') || '', yours: search.get('benim') === '1' });
/** The conversations of one project, as its page shows them. */
export const projectConversations = (key, search, limit = 40) => ({ project: key, yours: conversationFilters(search).yours, limit });
export const calendarMonth = (search) => (/^\d{4}-\d{2}$/.test(search.get('ay') || '') ? search.get('ay') : dayKey().slice(0, 7));

export const dayPath = (day) => (day === dayKey() ? '/' : `/gun/${day}`);

function dayPage(day) {
  const months = [...new Set(weekOf(day).map((d) => d.slice(0, 7)))];
  return [at.day(day), at.art(day), ...months.flatMap((m) => [at.counts(m), at.arts(m)]), at.messages(day), at.cover(day), at.workspace,
    ...(day === dayKey() ? [at.recent, at.triage(1)] : [])];
}

const SCREENS = [
  ['/', () => dayPage(dayKey())],
  ['/gun/:day', ({ day }) => (/^\d{4}-\d{2}-\d{2}$/.test(day) ? dayPage(day) : [])],
  ['/takvim', (_, search) => [at.month(calendarMonth(search)), at.drawing, at.year(calendarMonth(search).slice(0, 4))]],
  ['/projeler', () => [at.workspace, at.projectStats, at.projectReading]],
  ['/projeler/isler', () => [at.workspace]],
  ['/projeler/:id', (params, search) => [at.project(params.id), at.workspace, ...(search.get('sekme') === 'conversations' ? [at.conversations(projectConversations(params.id, search))] : [])]],
  ['/hafiza', () => [INBOX, at.triage(1), at.triage(300)]],
  ['/hafiza/kayitlar', (_, search) => [at.records({ ...recordFilters(search), limit: 60 })]],
  ['/hafiza/atlas', () => [ATLAS, at.relationships]],
  ['/arsiv', (_, search) => [at.conversations({ ...conversationFilters(search), query: search.get('q') || '', limit: 40 })]],
  ['/arsiv/konusma/:hash', ({ hash }) => [at.conversation(hash)]],
  ['/arsiv/dosyalar', () => [at.files({ query: '', status: '', offset: 0 })]],
  ['/arsiv/kisiler', () => [at.people]],
  ['/arsiv/arsivlenenler', () => [at.archived, ARCHIVED_RECORDS]],
  ['/sistem', () => [at.agents]],
  ['/sistem/kahya', () => [at.steward]],
  ['/sistem/saglik', () => [at.health, at.triage(1)]],
  ['/sistem/depolama', () => [at.storage]],
  ['/sistem/kaynaklar', () => [at.sources]],
  ['/sistem/ayarlar', () => [at.claude, at.drawing]],
];
/** A file is named by its path, or by its path and the part to open: C:\\notlar\\plan.md:3 */
export function filePart(name) {
  const [, path, part] = /^(.*?)(?::(\d+))?$/.exec(name);
  return [path, Number(part || 0)];
}
const PANELS = {
  record: (key) => [at.record(key)],
  task: (key) => [at.task(key), at.projects],
  person: (key) => [at.person(key)],
  file: (name) => [at.file(...filePart(name))],
  day: (day) => [at.art(day), at.day(day)],
};

/** What the panel beside a screen shows. */
export const panel = (type, key) => PANELS[type]?.(key) || [];

/** Everything a page address shows when it opens: the frame around the screen, the screen, and the panel beside it. */
export function screen(path, search, pinned = false) {
  const wanted = new Set([at.overview, at.art(dayKey()), ...(pinned ? [at.projects] : [])]);
  for (const [pattern, answers] of SCREENS) {
    const params = match(pattern, path);
    if (!params) continue;
    for (const one of answers(params, search)) wanted.add(one);
    break;
  }
  const [, type, key] = /^(\w+):(.+)$/.exec(search.get('panel') || '') || [];
  for (const one of panel(type, key)) wanted.add(one);
  return [...wanted];
}

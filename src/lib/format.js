// Every date is shown in Europe/Istanbul, the user's own calendar, regardless of source format.
const TZ = 'Europe/Istanbul';
const dayFmt = /* @__PURE__ */ new Intl.DateTimeFormat('en-CA', { timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit' });
const timeFmt = /* @__PURE__ */ new Intl.DateTimeFormat('tr-TR', { timeZone: TZ, hour: '2-digit', minute: '2-digit' });
const shortFmt = /* @__PURE__ */ new Intl.DateTimeFormat('tr-TR', { timeZone: TZ, day: 'numeric', month: 'short' });
const longFmt = /* @__PURE__ */ new Intl.DateTimeFormat('tr-TR', { timeZone: TZ, day: 'numeric', month: 'long', year: 'numeric' });
const fullFmt = /* @__PURE__ */ new Intl.DateTimeFormat('tr-TR', { timeZone: TZ, day: 'numeric', month: 'long', year: 'numeric', hour: '2-digit', minute: '2-digit' });
const monthFmt = /* @__PURE__ */ new Intl.DateTimeFormat('tr-TR', { timeZone: TZ, month: 'long', year: 'numeric' });
const weekdayFmt = /* @__PURE__ */ new Intl.DateTimeFormat('tr-TR', { timeZone: TZ, weekday: 'long' });
const number = /* @__PURE__ */ new Intl.NumberFormat('tr-TR');

/** Accepts ISO strings, Unix seconds or milliseconds (as numbers or strings). */
export function toDate(value) {
  if (value === null || value === undefined || value === '') return null;
  if (value instanceof Date) return Number.isNaN(value.getTime()) ? null : value;
  const numeric = typeof value === 'number' ? value : /^\d+(\.\d+)?$/.test(String(value)) ? Number(value) : null;
  const date = numeric !== null ? new Date(numeric > 1e11 ? numeric : numeric * 1000) : new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}

export const dayKey = (value = new Date()) => {
  const date = toDate(value);
  return date ? dayFmt.format(date) : '';
};

export function fromDayKey(key) {
  const [y, m, d] = key.split('-').map(Number);
  return new Date(Date.UTC(y, m - 1, d, 9));
}

export function shiftDay(key, days) {
  const date = fromDayKey(key);
  date.setUTCDate(date.getUTCDate() + days);
  return dayKey(date);
}

/** The seven days of the week around a day, Monday first. */
export function weekOf(key) {
  const monday = shiftDay(key, -((fromDayKey(key).getUTCDay() + 6) % 7));
  return Array.from({ length: 7 }, (_, i) => shiftDay(monday, i));
}

export const time = (value) => (toDate(value) ? timeFmt.format(toDate(value)) : '');
export const shortDate = (value) => (toDate(value) ? shortFmt.format(toDate(value)) : '');
export const longDate = (value) => (toDate(value) ? longFmt.format(toDate(value)) : '');
export const fullDate = (value) => (toDate(value) ? fullFmt.format(toDate(value)) : '');
export const monthYear = (value) => (toDate(value) ? monthFmt.format(toDate(value)) : '');
export const weekday = (value) => (toDate(value) ? weekdayFmt.format(toDate(value)) : '');
export const num = (value) => number.format(value ?? 0);

export function relative(value) {
  const date = toDate(value);
  if (!date) return '';
  const seconds = Math.round((Date.now() - date.getTime()) / 1000);
  if (seconds < 45) return 'az önce';
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} dk önce`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} sa önce`;
  const today = dayKey();
  const key = dayKey(date);
  if (key === shiftDay(today, -1)) return `dün ${time(date)}`;
  const days = Math.round(hours / 24);
  if (days < 7) return `${days} gün önce`;
  return date.getFullYear() === new Date().getFullYear() ? shortDate(date) : longDate(date);
}

export function bytes(value) {
  if (value === null || value === undefined) return '—';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let size = value;
  let unit = 0;
  while (size >= 1000 && unit < units.length - 1) {
    size /= 1000;
    unit += 1;
  }
  return `${size >= 100 || unit === 0 ? Math.round(size) : size.toFixed(1).replace('.', ',')} ${units[unit]}`;
}

export function greeting(date = new Date()) {
  const hour = Number(new Intl.DateTimeFormat('tr-TR', { timeZone: TZ, hour: 'numeric', hourCycle: 'h23' }).format(date));
  if (hour < 5) return 'İyi geceler';
  if (hour < 12) return 'Günaydın';
  if (hour < 18) return 'İyi günler';
  return 'İyi akşamlar';
}

export const plural = (count, word) => `${num(count)} ${word}`;

export function shortId(id = '') {
  const parts = String(id).split('-');
  return parts.length > 1 ? `${parts.slice(0, -1).join('-')}-${parts.at(-1).slice(0, 6)}` : String(id).slice(0, 10);
}

/** Text copied from a rich editor carries its marks escaped ("\*\*") and a "\" at the end of its lines. */
export const unescaped = (text = '') => String(text).replace(/\\([*#|[\]])/g, '$1').replace(/\\(?=\s*(\n|$))/g, '');

/** Previews never show markup or wrapper tags from transcripts. */
export const plain = (text = '') => unescaped(text).replace(/<[^>]{1,200}>/g, ' ').replace(/!?\[([^\]]*)\]\([^)]*\)?/g, '$1').replace(/\*\*|__|`+|^#{1,6}\s/gm, '').replace(/\s+/g, ' ').trim();

/** A title taken from a message is the first words of the text itself; then the text alone is enough. */
export const titleIsText = (title, text) => Boolean(title && text) && plain(text).startsWith(plain(title).replace(/…$/, '').slice(0, 60));

/** How long until a moment that has not come yet. */
export function until(value) {
  const date = toDate(value);
  if (!date) return '';
  const minutes = Math.round((date.getTime() - Date.now()) / 60000);
  if (minutes < 1) return 'birazdan';
  return minutes < 60 ? `${minutes} dk sonra` : `${Math.round(minutes / 60)} sa sonra`;
}

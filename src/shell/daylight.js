// The interface wears the colour of the day's drawing: one hue, picked from its palette, feeds every tone in tokens.css.
import { dayKey } from '../lib/format.js';

const KEY = 'gabios.day';

/** #rrggbb → OKLCH lightness, chroma, hue. */
function lch(hex) {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const v = parseInt(hex.slice(i, i + 2), 16) / 255;
    return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  });
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
  const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
  const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
  const a = 1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s;
  const bb = 0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s;
  return { l: 0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s, c: Math.hypot(a, bb), h: (Math.atan2(bb, a) * 180 / Math.PI + 360) % 360 };
}

/** The palette's most saturated colour that is neither near-black nor near-white. */
export function dayColour(palette) {
  const usable = (palette || []).filter((hex) => /^#[0-9a-f]{6}$/i.test(hex)).map((hex) => ({ hex, ...lch(hex) }));
  if (!usable.length) return null;
  const weight = (x) => x.c * (x.l > 0.45 && x.l < 0.9 ? 1 : 0.4);
  return usable.sort((a, b) => weight(b) - weight(a))[0];
}

const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
let worn = '';

/** `keep` stores the colour, so the next load paints with it before any data arrives. */
export function wear(palette, keep = true) {
  const colour = dayColour(palette);
  if (!colour) return;
  const value = { h: colour.h.toFixed(1), c: clamp(colour.c, 0.07, 0.19).toFixed(3), l: clamp(colour.l, 0.7, 0.86).toFixed(3) };
  const text = JSON.stringify(value);
  if (keep) { try { localStorage.setItem(KEY, text); } catch { /* private mode: the next load starts with the default colour */ } }
  if (text === worn) return;
  worn = text;
  const root = document.documentElement.style;
  root.setProperty('--dh', value.h);
  root.setProperty('--dc', value.c);
  root.setProperty('--dl', value.l);
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content', colour.hex);
  tabIcon(value);
}

/** The browser tab shows today's leaf: the number on the day's colour. */
function tabIcon({ h, c, l }) {
  const number = Number(dayKey().slice(8));
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" fill="oklch(${l} ${c} ${h})"/><rect width="32" height="6" fill="oklch(.2 .04 ${h})"/><text x="16" y="26" text-anchor="middle" font-family="Arial" font-weight="900" font-size="19" letter-spacing="-1" fill="oklch(.2 .04 ${h})">${number}</text></svg>`;
  document.querySelector('link[rel="icon"]')?.setAttribute('href', `data:image/svg+xml,${encodeURIComponent(svg)}`);
}

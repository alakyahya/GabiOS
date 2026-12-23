// The page the service opens in a hidden browser (backend/art_film.py). It asks for drawings, films them, and closes itself.
import { record } from './film.js';

const headers = { 'X-GabiOS-Token': document.querySelector('meta[name="gabios-token"]')?.content || '' };
const base = '/api/day-art/films';

async function send(path, method, body) {
  const response = await fetch(`${base}/${path}`, { method, headers, body });
  if (!response.ok) throw new Error(`${path}: ${response.status}`);
}

async function work() {
  for (;;) {
    const job = await (await fetch(`${base}/next`, { cache: 'no-store' })).json();
    if (!job.day) return;
    const place = `${job.day}/${job.revision}`;
    try {
      const svg = await (await fetch(job.url)).text();
      const keep = (kind, blob) => send(`${place}/${kind}`, 'PUT', blob);
      // Some browsers cannot encode to a fixed quality; those get a fixed bit rate.
      await record(svg, job.want, keep).catch(() => record(svg, job.want, keep, false));
    } catch (error) {
      await send(`${place}/failed`, 'POST', String(error).slice(0, 300));
    }
  }
}

work().finally(() => window.close());

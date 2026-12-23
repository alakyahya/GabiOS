// Turns a drawing (an SVG that moves by itself) into films and a still, frame by frame, faster than it would play.
import { webm } from './webm.js';

// AV1 quantizers (0-255, lower is better): `sharp` for the first frame, `rest` for the changes after it, and once a second
// `clean`, which wipes away the specks those changes leave. A bit rate instead would start every round with a blurred frame.
export const SIZES = {
  film: { width: 1200, height: 800, every: 1, sharp: 80, clean: 120, rest: 200, bitrate: 1_200_000, av1: 'av01.0.08M.08' },
  mini: { width: 480, height: 320, every: 2, sharp: 90, clean: 130, rest: 200, bitrate: 200_000, av1: 'av01.0.01M.08' },
};
const FPS = 24;
const LONGEST = 14; // seconds; a longer loop is cut and faded into its own beginning
const CUT = 10;
const FADE = 0.7;
const HOLD = 2; // how long a scene that is told once rests on its last frame before it fades back to the start
const LOOKS = 12; // moments compared to find the one a circle starts with

const UNITS = { ms: 0.001, s: 1, min: 60, h: 3600 };
const seconds = (text) => { const m = /^\s*([+-]?[\d.]+)\s*(ms|s|min|h)?\s*$/.exec(text || ''); return m ? Number(m[1]) * UNITS[m[2] || 's'] : null; };
const gcd = (a, b) => (b < 1 ? a : gcd(b, a % b));

/**
 * How the drawing becomes a film that runs in circles. `at(t)` names the moment of the drawing shown at second t and,
 * while one part fades into another, a second moment and how much of it shows. A scene told once starts with its last
 * frame, a complete picture; a `circle` may start anywhere, so `record` looks for its fullest moment.
 */
export function timeline(root) {
  const moves = [...root.querySelectorAll('animate, animateTransform, animateMotion, set')];
  let loop = 1, settled = 0, once = 0, loops = false;
  for (const el of moves) {
    const dur = seconds(el.getAttribute('dur')) || 0;
    const begin = Math.max(0, seconds((el.getAttribute('begin') || '0').split(';')[0]) || 0);
    const repeat = el.getAttribute('repeatCount');
    if (repeat === 'indefinite') {
      const ms = Math.max(1, Math.round(dur * 1000));
      loops = true;
      loop = (loop / gcd(loop, ms)) * ms;
      settled = Math.max(settled, begin);
    } else once = Math.max(once, begin + dur * (Number(repeat) || 1));
  }
  if (!moves.length) return { moves, length: 0, at: () => [0] };
  if (!loops) {
    const told = Math.min(once, LONGEST);
    return { moves, length: HOLD + told, at: (t) => (t >= HOLD ? [t - HOLD] : t > HOLD - FADE ? [told, 0, 1 - (HOLD - t) / FADE] : [told]) };
  }
  // Everything that happens only once is over before the film starts, so its last frame meets its first.
  loop /= 1000;
  const from = Math.max(settled, once);
  if (loop > LONGEST) return { moves, circle: true, length: CUT, at: (t) => (t > CUT - FADE ? [from + FADE + t, from + FADE + t - CUT, 1 - (CUT - t) / FADE] : [from + FADE + t]) };
  const start = Math.ceil(from / loop - 1e-6) * loop;
  return { moves, circle: true, length: loop * Math.max(1, Math.ceil(5 / loop)), at: (t) => [start + t] };
}

/** The picture as it looks `at` seconds after it started: every start time moves back by that much. */
async function moment(root, begins, at) {
  for (const { el, begin } of begins) {
    el.setAttribute('begin', begin.map((part) => { const s = seconds(part); return s === null ? part : `${(s - at).toFixed(4)}s`; }).join(';'));
  }
  const url = URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(root)], { type: 'image/svg+xml' }));
  try {
    const img = new Image(SIZES.film.width, SIZES.film.height);
    img.src = url;
    await img.decode();
    return img;
  } finally { URL.revokeObjectURL(url); }
}

/**
 * How far into its circle a film should start. Many scenes begin with an empty stage, and the first frame is also the
 * picture in the calendar. A start that is nearly as full as the fullest moment stays where it is.
 */
async function fullest(root, begins, length, at) {
  const width = 240, height = 160;
  const g = new OffscreenCanvas(width, height).getContext('2d', { willReadFrequently: true });
  const looks = [];
  for (let i = 0; i < LOOKS; i++) {
    g.drawImage(await moment(root, begins, at((length * i) / LOOKS)[0]), 0, 0, width, height);
    const { data } = g.getImageData(0, 0, width, height);
    const edges = new Uint16Array(width * (height - 1));
    for (let k = 0; k < edges.length * 4; k++) if (k % 4 !== 3) edges[k >> 2] += Math.abs(data[k] - data[k + 4]) + Math.abs(data[k] - data[k + width * 4]);
    looks.push(edges);
  }
  // What never changes, such as the grain of the paper, says nothing about how full a moment is.
  const always = looks[0].map((_, p) => Math.min(...looks.map((edges) => edges[p])));
  const seen = looks.map((edges) => edges.reduce((sum, edge, p) => sum + edge - always[p], 0));
  const most = Math.max(...seen);
  return seen[0] >= most * 0.8 ? 0 : (length * seen.findIndex((edges) => edges >= most * 0.97)) / LOOKS;
}

async function encoder({ width, height, every, sharp, clean, rest, bitrate, av1 }, byQuality) {
  const common = { width, height, framerate: FPS / every, latencyMode: 'quality' };
  let codec = 'V_AV1', config = { codec: av1, ...common, ...(byQuality ? { bitrateMode: 'quantizer' } : { bitrate }) };
  if (!(await VideoEncoder.isConfigSupported(config)).supported) {
    codec = 'V_VP9';
    config = { codec: 'vp09.00.40.08', ...common, bitrate: bitrate * 1.5 };
  }
  const canvas = new OffscreenCanvas(width, height);
  const g = canvas.getContext('2d');
  g.imageSmoothingQuality = 'high';
  const chunks = [];
  let description, failed;
  const video = new VideoEncoder({
    output(chunk, meta) {
      const data = new Uint8Array(chunk.byteLength);
      chunk.copyTo(data);
      chunks.push({ time: chunk.timestamp / 1000, key: chunk.type === 'key', data });
      description ??= meta?.decoderConfig?.description;
    },
    error(e) { failed = e; },
  });
  video.configure(config);
  return {
    async add(source, index) {
      if (index % every) return;
      g.drawImage(source, 0, 0, width, height);
      const frame = new VideoFrame(canvas, { timestamp: Math.round((index * 1e6) / FPS), duration: Math.round((every * 1e6) / FPS) });
      try {
        const quantizer = index === 0 ? sharp : index % FPS ? rest : clean;
        video.encode(frame, { keyFrame: index === 0, ...(config.bitrateMode === 'quantizer' ? { av1: { quantizer } } : {}) });
      } finally { frame.close(); }
      while (video.encodeQueueSize > 6 && !failed) await new Promise((r) => setTimeout(r));
      if (failed) throw failed;
    },
    async finish(frames) {
      await video.flush();
      if (failed) throw failed;
      video.close();
      return webm({ codec, width, height, durationMs: (frames / FPS) * 1000, chunks, description });
    },
  };
}

/** Calls `keep(kind, blob)` for the still and, when the drawing moves, for its films. */
export async function record(svg, want, keep, byQuality = true) {
  const root = new DOMParser().parseFromString(svg, 'image/svg+xml').documentElement;
  if (root.localName !== 'svg' || root.querySelector('parsererror')) throw new Error('The drawing is not a readable SVG.');
  const { moves, circle, length, at } = timeline(root);
  const begins = moves.map((el) => ({ el, begin: (el.getAttribute('begin') || '0s').split(';') }));
  const { width, height } = SIZES.film;
  const canvas = new OffscreenCanvas(width, height);
  const g = canvas.getContext('2d');
  const frames = Math.round(length * FPS);
  const lead = circle ? await fullest(root, begins, length, at) : 0;
  const films = await Promise.all(want.filter((kind) => SIZES[kind] && frames).map(async (kind) => [kind, await encoder(SIZES[kind], byQuality)]));
  let shown = null;
  for (let i = 0; i < (films.length ? frames : 1); i++) {
    const [first, second, amount] = at(i / FPS);
    if (second !== undefined || first !== shown) {
      g.globalAlpha = 1;
      g.drawImage(await moment(root, begins, lead + first), 0, 0, width, height);
      if (second !== undefined) {
        g.globalAlpha = amount;
        g.drawImage(await moment(root, begins, lead + second), 0, 0, width, height);
      }
      shown = second === undefined ? first : null;
    }
    if (i === 0 && want.includes('still')) {
      const small = new OffscreenCanvas(SIZES.mini.width, SIZES.mini.height);
      const s = small.getContext('2d');
      s.imageSmoothingQuality = 'high';
      s.drawImage(canvas, 0, 0, small.width, small.height);
      await keep('still', await small.convertToBlob({ type: 'image/webp', quality: 0.82 }));
    }
    for (const [, film] of films) await film.add(canvas, i);
  }
  for (const [kind, film] of films) await keep(kind, await film.finish(frames));
}

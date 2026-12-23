// The smallest WebM file a browser plays: one video track, one cluster, one cue at the start.
const join = (...parts) => {
  const list = parts.map((p) => (p instanceof Uint8Array ? p : Uint8Array.from(p)));
  const out = new Uint8Array(list.reduce((n, p) => n + p.length, 0));
  let at = 0;
  for (const p of list) { out.set(p, at); at += p.length; }
  return out;
};
const uint = (n) => {
  const out = [];
  for (let v = n; v > 0 || !out.length; v = Math.floor(v / 256)) out.unshift(v % 256);
  return out;
};
const size = (n) => {
  const out = new Uint8Array(8);
  for (let i = 7, v = n; i > 0; i--, v = Math.floor(v / 256)) out[i] = v % 256;
  out[0] = 1;
  return out;
};
const element = (id, ...body) => { const content = join(...body); return join(uint(id), size(content.length), content); };
const float = (n) => { const b = new Uint8Array(8); new DataView(b.buffer).setFloat64(0, n); return b; };
const text = (s) => new TextEncoder().encode(s);

/** chunks: [{ time (ms), key, data }], in order. `codec` is the Matroska name, such as V_AV1. */
export function webm({ codec, width, height, durationMs, chunks, description }) {
  const head = element(0x1A45DFA3, element(0x4286, [1]), element(0x42F7, [1]), element(0x42F2, [4]), element(0x42F3, [8]),
    element(0x4282, text('webm')), element(0x4287, [4]), element(0x4285, [2]));
  const info = element(0x1549A966, element(0x2AD7B1, uint(1000000)), element(0x4489, float(durationMs)), element(0x4D80, text('GabiOS')), element(0x5741, text('GabiOS')));
  const track = element(0x1654AE6B, element(0xAE, element(0xD7, [1]), element(0x73C5, [1]), element(0x9C, [0]), element(0x83, [1]), element(0x86, text(codec)),
    ...(description ? [element(0x63A2, new Uint8Array(description))] : []), element(0xE0, element(0xB0, uint(width)), element(0xBA, uint(height)))));
  const blocks = chunks.map((c) => { const t = Math.round(c.time); return element(0xA3, [0x81, t >> 8, t & 255, c.key ? 0x80 : 0], c.data); });
  const cluster = element(0x1F43B675, element(0xE7, [0]), ...blocks);
  const cues = (at) => element(0x1C53BB6B, element(0xBB, element(0xB3, [0]), element(0xB7, element(0xF7, [1]), element(0xF1, at))));
  const where = new Uint8Array(4);
  new DataView(where.buffer).setUint32(0, info.length + track.length + cues(where).length);
  return new Blob([head, element(0x18538067, info, track, cues(where), cluster)], { type: 'video/webm' });
}

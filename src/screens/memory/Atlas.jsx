import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Maximize, Network } from 'lucide-react';
import { useQuery } from '../../lib/store.js';
import { at, ATLAS } from '../../lib/data.js';
import { RELATION_TYPES, agentKey, kindLabel } from '../../lib/labels.js';
import { num } from '../../lib/format.js';
import { Agent, Button, Empty, Skeleton, Segmented } from '../../ui/index.jsx';
import { openPanel } from '../../shell/ui-state.js';

const AGENT_KEYS = ['claude', 'codex', 'hermes', 'antigravity', 'ollama', 'gemini', 'self', 'other'];
const EDGE_COLOR = { contradicts: '--risk', supports: '--ok', supersedes: '--stamp' };

function css(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || '#888';
}

/** Every project is a disc of its records, packed around the largest one. The same data always gives the same map. */
function layout(records) {
  const projects = new Map();
  for (const r of records) projects.set(r.project, [...(projects.get(r.project) || []), r]);
  const hubs = [...projects].sort((a, b) => b[1].length - a[1].length);
  const placed = [];
  const nodes = [];
  for (const [name, items] of hubs) {
    const size = 11 * Math.sqrt(items.length) + 8;
    // Room for the name above the disc.
    const reach = Math.max(size, name.length * 3.6) + 13;
    let spot = { x: 0, y: 0 };
    for (let step = 0; placed.length && step < 6000; step += 1) {
      const angle = step * 0.35;
      const away = 5 * angle;
      spot = { x: Math.cos(angle) * away * 1.7, y: Math.sin(angle) * away * 0.85 };
      if (placed.every((o) => Math.hypot(o.x - spot.x, o.y - spot.y) > o.reach + reach)) break;
    }
    const hub = { ...spot, reach, size, name, count: items.length };
    placed.push(hub);
    items.sort((a, b) => String(a.agent).localeCompare(String(b.agent))).forEach((record, i) => {
      const angle = i * 2.39996;
      const away = 11 * Math.sqrt(i + 0.35);
      nodes.push({ id: record.id, record, label: record.title, r: 4 + Math.min(2.5, record.sources_total / 2), x: hub.x + Math.cos(angle) * away, y: hub.y + Math.sin(angle) * away });
    });
  }
  return { hubs: placed, nodes };
}

/** Records gathered by project; typed relationships are drawn between them. */
export default function Atlas() {
  const { data, loading } = useQuery(ATLAS);
  const { data: rel } = useQuery(at.relationships);
  const [status, setStatus] = useState('all');
  const canvasRef = useRef(null);
  const wrapRef = useRef(null);
  const view = useRef({ x: 0, y: 0, k: 1 });
  const [hover, setHover] = useState(null);

  const graph = useMemo(() => {
    const records = (data?.items || []).filter((r) => status === 'all' || r.status === status);
    const { hubs, nodes } = layout(records);
    const index = Object.fromEntries(nodes.map((n) => [n.id, n]));
    const strong = (rel?.relationships || []).filter((e) => index[e.from_id] && index[e.to_id]).map((e) => ({ source: index[e.from_id], target: index[e.to_id], type: e.type }));
    const agents = [...new Set(records.map((r) => r.agent).filter((a) => a && agentKey(a) !== 'other'))];
    return { nodes, hubs, agents, strong };
  }, [data, rel, status]);

  useEffect(() => {
    const canvas = canvasRef.current;
    const wrap = wrapRef.current;
    if (!canvas || !graph.nodes.length) return undefined;
    const ctx = canvas.getContext('2d');
    const colors = {};
    const readColors = () => {
      for (const v of ['--ok', '--risk', '--stamp', '--ink', '--ink-3', '--canvas', '--surface-2', ...AGENT_KEYS.map((k) => `--a-${k}`)]) colors[v] = css(v);
    };
    readColors();
    /** Everything in view, centred. */
    function fit() {
      const rect = wrap.getBoundingClientRect();
      const left = Math.min(...graph.hubs.map((h) => h.x - h.reach));
      const right = Math.max(...graph.hubs.map((h) => h.x + h.reach));
      const top = Math.min(...graph.hubs.map((h) => h.y - h.size - 26));
      const bottom = Math.max(...graph.hubs.map((h) => h.y + h.size + 10));
      const k = Math.min(2, rect.width / (right - left), (rect.height - 40) / (bottom - top));
      view.current = { x: rect.width / 2 - ((left + right) / 2) * k, y: (rect.height - 20) / 2 - ((top + bottom) / 2) * k, k, moved: false };
    }
    const resize = () => {
      const rect = wrap.getBoundingClientRect();
      const ratio = devicePixelRatio || 1;
      canvas.width = rect.width * ratio;
      canvas.height = rect.height * ratio;
      canvas.style.width = `${rect.width}px`;
      canvas.style.height = `${rect.height}px`;
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      if (!view.current.moved) fit();
    };
    resize();
    const observer = new ResizeObserver(() => { resize(); draw(); });
    observer.observe(wrap);
    const scheme = matchMedia('(prefers-color-scheme: dark)');
    const onTheme = () => { readColors(); draw(); };
    scheme.addEventListener('change', onTheme);
    const themeObserver = new MutationObserver(onTheme);
    themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme', 'style'] });

    function draw() {
      const { x, y, k } = view.current;
      const rect = wrap.getBoundingClientRect();
      ctx.clearRect(0, 0, rect.width, rect.height);
      ctx.save();
      ctx.translate(x, y);
      ctx.scale(k, k);
      ctx.fillStyle = colors['--surface-2'];
      for (const h of graph.hubs) {
        ctx.beginPath();
        ctx.arc(h.x, h.y, h.size, 0, Math.PI * 2);
        ctx.fill();
      }
      for (const n of graph.nodes) {
        // Colour says who the record came from; a hollow dot is not approved yet.
        const colour = colors[`--a-${agentKey(n.record.agent)}`];
        const approved = n.record.status === 'Geçerli';
        ctx.beginPath();
        ctx.arc(n.x, n.y, approved ? n.r : n.r - 1, 0, Math.PI * 2);
        if (approved) { ctx.fillStyle = colour; ctx.fill(); }
        else { ctx.lineWidth = 2; ctx.strokeStyle = colour; ctx.stroke(); }
        if (hoverRef.current === n) {
          ctx.lineWidth = 2.5 / k;
          ctx.strokeStyle = colors['--ink'];
          ctx.stroke();
        }
      }
      ctx.lineWidth = 1.75 / k;
      for (const l of graph.strong) {
        ctx.strokeStyle = colors[EDGE_COLOR[l.type] || '--ink-3'];
        ctx.beginPath();
        ctx.moveTo(l.source.x, l.source.y);
        ctx.quadraticCurveTo((l.source.x + l.target.x) / 2 + (l.target.y - l.source.y) * 0.12, (l.source.y + l.target.y) / 2 - (l.target.x - l.source.x) * 0.12, l.target.x, l.target.y);
        ctx.stroke();
      }
      ctx.textAlign = 'center';
      ctx.fillStyle = colors['--ink'];
      // Largest projects first; a name that would run into one already written waits until there is room.
      const written = [];
      for (const h of graph.hubs) {
        const size = Math.max(11 / k, Math.max(11, Math.min(20, h.size / 4)) / Math.max(1, k / 1.4));
        ctx.font = `700 ${size}px "Schibsted Grotesk", system-ui, sans-serif`;
        const half = ctx.measureText(h.name).width / 2 + 3 / k;
        const y = h.y - h.size - 6;
        const box = { l: h.x - half, r: h.x + half, t: y - size, b: y + size * 0.3 };
        if (!view.current.moved && (x + box.l * k < 0 || x + box.r * k > rect.width)) continue;
        if (written.some((o) => box.l < o.r && box.r > o.l && box.t < o.b && box.b > o.t)) continue;
        written.push(box);
        ctx.fillText(h.name, h.x, y);
      }
      ctx.restore();
    }
    draw();

    // ---- interaction ---------------------------------------------------------
    const toWorld = (event) => {
      const rect = canvas.getBoundingClientRect();
      const { x, y, k } = view.current;
      return { x: (event.clientX - rect.left - x) / k, y: (event.clientY - rect.top - y) / k };
    };
    const pick = (event) => {
      const p = toWorld(event);
      let best = null;
      let bestD = Infinity;
      for (const n of graph.nodes) {
        const d = Math.hypot(n.x - p.x, n.y - p.y);
        if (d < n.r + 4 / view.current.k && d < bestD) { best = n; bestD = d; }
      }
      return best;
    };
    let drag = null;
    const onDown = (event) => {
      drag = { node: pick(event), sx: event.clientX, sy: event.clientY, vx: view.current.x, vy: view.current.y, moved: false };
      canvas.setPointerCapture(event.pointerId);
    };
    const onMove = (event) => {
      if (drag) {
        const dx = event.clientX - drag.sx;
        const dy = event.clientY - drag.sy;
        if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true;
        if (!drag.moved) return;
        view.current = { ...view.current, x: drag.vx + dx, y: drag.vy + dy, moved: true };
        draw();
        return;
      }
      const node = pick(event);
      if (node !== hoverRef.current) {
        hoverRef.current = node;
        canvas.style.cursor = node ? 'pointer' : 'grab';
        const rect = canvas.getBoundingClientRect();
        setHover(node ? { node, x: event.clientX - rect.left, y: event.clientY - rect.top } : null);
        draw();
      }
    };
    const onUp = (event) => {
      if (drag && !drag.moved && drag.node) openPanel('record', drag.node.id);
      drag = null;
      canvas.releasePointerCapture?.(event.pointerId);
    };
    const onWheel = (event) => {
      event.preventDefault();
      const rect = canvas.getBoundingClientRect();
      const mx = event.clientX - rect.left;
      const my = event.clientY - rect.top;
      const factor = Math.exp(-event.deltaY * 0.0015);
      const k = Math.min(4, Math.max(0.25, view.current.k * factor));
      view.current.x = mx - ((mx - view.current.x) * k) / view.current.k;
      view.current.y = my - ((my - view.current.y) * k) / view.current.k;
      view.current.k = k;
      view.current.moved = true;
      draw();
    };
    canvas.addEventListener('pointerdown', onDown);
    canvas.addEventListener('pointermove', onMove);
    canvas.addEventListener('pointerup', onUp);
    canvas.addEventListener('wheel', onWheel, { passive: false });
    resetRef.current = () => { fit(); draw(); };
    return () => {
      observer.disconnect();
      themeObserver.disconnect();
      scheme.removeEventListener('change', onTheme);
      canvas.removeEventListener('pointerdown', onDown);
      canvas.removeEventListener('pointermove', onMove);
      canvas.removeEventListener('pointerup', onUp);
      canvas.removeEventListener('wheel', onWheel);
    };
  }, [graph]);

  const hoverRef = useRef(null);
  const resetRef = useRef(() => {});

  if (loading) return <Skeleton rows={6} />;
  if (!graph.nodes.length) return <Empty center icon={Network} title="Gösterilecek kayıt yok" />;
  return (
    <div style={{ display: 'grid', gap: 14 }}>
      <div className="toolbar">
        <Segmented label="Durum" value={status} onChange={setStatus} items={[
          { value: 'all', label: 'Tümü' }, { value: 'Geçerli', label: 'Geçerli' }, { value: 'İncelemede', label: 'İncelemede' },
        ]} />
        <div className="atlas-legend">
          {graph.agents.map((name) => <Agent key={name} name={name} />)}
          {graph.nodes.some((n) => n.record.status !== 'Geçerli') && <span><i className="ring" /> onaylanmamış</span>}
          {graph.strong.some((l) => l.type === 'contradicts') && <span><b style={{ background: 'var(--risk)' }} /> çelişir</span>}
          {graph.strong.some((l) => l.type === 'supersedes') && <span><b style={{ background: 'var(--stamp)' }} /> yerine geçer</span>}
        </div>
        <Button size="sm" variant="quiet" icon={Maximize} onClick={() => resetRef.current()} style={{ marginLeft: 'auto' }}>Ortala</Button>
      </div>
      <div className="atlas" ref={wrapRef}>
        <canvas ref={canvasRef} role="img" aria-label={`${num(graph.nodes.length)} kayıt, ${graph.hubs.length} proje kümesi ve ${graph.strong.length} ilişki içeren hafıza atlası`} />
        {hover && (
          <div className="atlas-tip" style={{ left: hover.x + 14, top: hover.y + 14 }}>
            <b>{hover.node.label}</b><span>{kindLabel(hover.node.record.kind)}, {hover.node.record.status.toLocaleLowerCase('tr-TR')}, {hover.node.record.sources_total} kanıt</span>
          </div>
        )}
        <p className="atlas-hint">Sürükleyerek kaydır, tekerlekle yakınlaştır, noktaya tıklayıp kaydı aç.</p>
      </div>
      <details className="atlas-table">
        <summary>Atlası tablo olarak gör</summary>
        <div className="table-wrap" style={{ marginTop: 10 }}>
          <table className="table">
            <thead><tr><th>Proje</th><th className="num">Kayıt</th></tr></thead>
            <tbody>{graph.hubs.map(({ name, count }) => <tr key={name}><td>{name}</td><td className="num">{num(count)}</td></tr>)}</tbody>
          </table>
          {graph.strong.length > 0 && (
            <table className="table">
              <thead><tr><th>Kayıt</th><th>İlişki</th><th>Kayıt</th></tr></thead>
              <tbody>{graph.strong.map((l, i) => <tr key={i} onClick={() => openPanel('record', l.source.id)}><td>{l.source.label}</td><td>{RELATION_TYPES[l.type]}</td><td>{l.target.label}</td></tr>)}</tbody>
            </table>
          )}
        </div>
      </details>
    </div>
  );
}

import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Maximize, Network } from 'lucide-react';
import { useQuery } from '../../lib/store.js';
import { RELATION_TYPES, kindLabel } from '../../lib/labels.js';
import { num } from '../../lib/format.js';
import { Button, Empty, Skeleton, Segmented } from '../../ui/index.jsx';
import { openPanel } from '../../shell/ui-state.js';

const STATUS_COLOR = { Geçerli: '--ok', İncelemede: '--warn', Taslak: '--ink-4' };
const EDGE_COLOR = { contradicts: '--risk', supports: '--ok', supersedes: '--stamp' };

function css(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || '#888';
}

/** Records cluster around their project; typed relationships are drawn as strong edges. */
export default function Atlas() {
  const { data, loading } = useQuery('v3/records?atlas', '/api/v3/records', { query: { limit: 1000 } });
  const { data: rel } = useQuery('v2/relationships', '/api/v2/relationships');
  const [status, setStatus] = useState('all');
  const canvasRef = useRef(null);
  const wrapRef = useRef(null);
  const view = useRef({ x: 0, y: 0, k: 1 });
  const [hover, setHover] = useState(null);

  const graph = useMemo(() => {
    const records = (data?.items || []).filter((r) => status === 'all' || r.status === status);
    const projects = {};
    for (const r of records) projects[r.project] = (projects[r.project] || 0) + 1;
    const nodes = [];
    const index = {};
    const hubs = Object.entries(projects).sort((a, b) => b[1] - a[1]);
    hubs.forEach(([name, count], i) => {
      const angle = (i / hubs.length) * Math.PI * 2;
      const node = { id: `hub:${name}`, hub: true, label: name, count, r: 10 + Math.sqrt(count) * 2.2, x: Math.cos(angle) * 320, y: Math.sin(angle) * 320, vx: 0, vy: 0 };
      index[node.id] = node;
      nodes.push(node);
    });
    for (const r of records) {
      const hub = index[`hub:${r.project}`];
      const node = { id: r.id, record: r, label: r.title, r: 4 + Math.min(4, r.sources_total), x: hub.x + (Math.random() - 0.5) * 60, y: hub.y + (Math.random() - 0.5) * 60, vx: 0, vy: 0, hub: false };
      index[r.id] = node;
      nodes.push(node);
    }
    const links = records.map((r) => ({ source: index[r.id], target: index[`hub:${r.project}`], weak: true }));
    for (const e of rel?.relationships || []) {
      if (index[e.from_id] && index[e.to_id]) links.push({ source: index[e.from_id], target: index[e.to_id], type: e.type });
    }
    return { nodes, links, hubs, strong: links.filter((l) => !l.weak) };
  }, [data, rel, status]);

  useEffect(() => {
    const canvas = canvasRef.current;
    const wrap = wrapRef.current;
    if (!canvas || !graph.nodes.length) return undefined;
    const ctx = canvas.getContext('2d');
    let alpha = 1;
    let frame;
    const colors = {};
    const readColors = () => {
      for (const v of ['--ok', '--warn', '--ink-4', '--risk', '--stamp', '--ink', '--ink-2', '--ink-3', '--line', '--line-strong', '--surface', '--canvas']) colors[v] = css(v);
    };
    readColors();
    const resize = () => {
      const rect = wrap.getBoundingClientRect();
      const ratio = devicePixelRatio || 1;
      canvas.width = rect.width * ratio;
      canvas.height = rect.height * ratio;
      canvas.style.width = `${rect.width}px`;
      canvas.style.height = `${rect.height}px`;
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      if (!view.current.init) view.current = { x: rect.width / 2, y: rect.height / 2, k: Math.min(1, rect.width / 900), init: true };
    };
    resize();
    const observer = new ResizeObserver(() => { resize(); draw(); });
    observer.observe(wrap);
    const scheme = matchMedia('(prefers-color-scheme: dark)');
    const onTheme = () => { readColors(); draw(); };
    scheme.addEventListener('change', onTheme);
    const themeObserver = new MutationObserver(onTheme);
    themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });

    function tick() {
      const { nodes, links } = graph;
      for (let i = 0; i < nodes.length; i += 1) {
        const a = nodes[i];
        for (let j = i + 1; j < nodes.length; j += 1) {
          const b = nodes[j];
          let dx = b.x - a.x;
          let dy = b.y - a.y;
          let d2 = dx * dx + dy * dy || 0.01;
          if (d2 > 90000) continue;
          const force = ((a.hub && b.hub ? 9000 : a.hub || b.hub ? 900 : 220) / d2) * alpha;
          const d = Math.sqrt(d2);
          dx /= d; dy /= d;
          a.vx -= dx * force; a.vy -= dy * force;
          b.vx += dx * force; b.vy += dy * force;
        }
      }
      for (const l of links) {
        const dx = l.target.x - l.source.x;
        const dy = l.target.y - l.source.y;
        const d = Math.sqrt(dx * dx + dy * dy) || 1;
        const rest = l.weak ? 34 + l.target.r : 80;
        const k = (l.weak ? 0.04 : 0.02) * alpha;
        const f = (d - rest) * k;
        const fx = (dx / d) * f;
        const fy = (dy / d) * f;
        if (!l.source.hub) { l.source.vx += fx; l.source.vy += fy; }
        if (!l.target.hub || !l.weak) { l.target.vx -= fx; l.target.vy -= fy; }
      }
      for (const n of nodes) {
        n.vx -= n.x * 0.002 * alpha;
        n.vy -= n.y * 0.002 * alpha;
        n.x += n.vx; n.y += n.vy;
        n.vx *= 0.82; n.vy *= 0.82;
      }
      alpha *= 0.985;
    }

    function draw() {
      const { x, y, k } = view.current;
      const rect = wrap.getBoundingClientRect();
      ctx.clearRect(0, 0, rect.width, rect.height);
      ctx.save();
      ctx.translate(x, y);
      ctx.scale(k, k);
      ctx.lineWidth = 1 / k;
      for (const l of graph.links) {
        ctx.strokeStyle = l.weak ? colors['--line'] : colors[EDGE_COLOR[l.type] || '--ink-3'];
        ctx.globalAlpha = l.weak ? 0.7 : 0.9;
        ctx.lineWidth = (l.weak ? 1 : 2) / k;
        ctx.beginPath();
        ctx.moveTo(l.source.x, l.source.y);
        ctx.lineTo(l.target.x, l.target.y);
        ctx.stroke();
      }
      ctx.globalAlpha = 1;
      for (const n of graph.nodes) {
        ctx.beginPath();
        ctx.arc(n.x, n.y, n.r, 0, Math.PI * 2);
        if (n.hub) {
          ctx.fillStyle = colors['--surface'];
          ctx.fill();
          ctx.lineWidth = 1.5 / k;
          ctx.strokeStyle = colors['--ink-2'];
          ctx.stroke();
        } else {
          ctx.fillStyle = colors[STATUS_COLOR[n.record.status] || '--ink-4'];
          ctx.fill();
        }
        if (hoverRef.current === n) {
          ctx.lineWidth = 2.5 / k;
          ctx.strokeStyle = colors['--stamp'];
          ctx.stroke();
        }
      }
      ctx.font = `600 ${12 / Math.max(k, 0.6)}px "Schibsted Grotesk", system-ui, sans-serif`;
      ctx.textAlign = 'center';
      for (const n of graph.nodes) {
        if (!n.hub) continue;
        ctx.fillStyle = colors['--ink'];
        ctx.fillText(n.label, n.x, n.y + n.r + 14 / Math.max(k, 0.6));
      }
      ctx.restore();
    }

    function loop() {
      if (alpha > 0.02) tick();
      draw();
      frame = alpha > 0.02 ? requestAnimationFrame(loop) : null;
    }
    const kick = () => { if (!frame) frame = requestAnimationFrame(loop); };
    const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (reduced) { for (let i = 0; i < 260; i += 1) tick(); draw(); } else loop();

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
      const node = pick(event);
      drag = { node, sx: event.clientX, sy: event.clientY, vx: view.current.x, vy: view.current.y, moved: false };
      canvas.setPointerCapture(event.pointerId);
    };
    const onMove = (event) => {
      if (drag) {
        const dx = event.clientX - drag.sx;
        const dy = event.clientY - drag.sy;
        if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true;
        if (drag.node && drag.moved) {
          const p = toWorld(event);
          drag.node.x = p.x; drag.node.y = p.y; drag.node.vx = 0; drag.node.vy = 0;
          alpha = Math.max(alpha, 0.3);
          kick();
        } else if (!drag.node) {
          view.current.x = drag.vx + dx;
          view.current.y = drag.vy + dy;
          draw();
        }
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
      if (drag && !drag.moved && drag.node && !drag.node.hub) openPanel('record', drag.node.id);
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
      draw();
    };
    canvas.addEventListener('pointerdown', onDown);
    canvas.addEventListener('pointermove', onMove);
    canvas.addEventListener('pointerup', onUp);
    canvas.addEventListener('wheel', onWheel, { passive: false });
    resetRef.current = () => {
      const rect = wrap.getBoundingClientRect();
      view.current = { x: rect.width / 2, y: rect.height / 2, k: Math.min(1, rect.width / 900), init: true };
      draw();
    };
    return () => {
      cancelAnimationFrame(frame);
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
          <span><i style={{ background: 'var(--ok)' }} /> Geçerli</span>
          <span><i style={{ background: 'var(--warn)' }} /> İncelemede</span>
          <span><i className="ring" /> Proje</span>
          <span><b style={{ background: 'var(--risk)' }} /> Çelişir</span>
          <span><b style={{ background: 'var(--stamp)' }} /> Yerine geçer</span>
        </div>
        <Button size="sm" variant="quiet" icon={Maximize} onClick={() => resetRef.current()} style={{ marginLeft: 'auto' }}>Ortala</Button>
      </div>
      <div className="atlas" ref={wrapRef}>
        <canvas ref={canvasRef} role="img" aria-label={`${num(graph.nodes.length - graph.hubs.length)} kayıt, ${graph.hubs.length} proje kümesi ve ${graph.strong.length} ilişki içeren hafıza atlası`} />
        {hover && (
          <div className="atlas-tip" style={{ left: hover.x + 14, top: hover.y + 14 }}>
            {hover.node.hub ? <><b>{hover.node.label}</b><span>{hover.node.count} kayıt</span></>
              : <><b>{hover.node.label}</b><span>{kindLabel(hover.node.record.kind)} · {hover.node.record.status} · {hover.node.record.sources_total} kanıt</span></>}
          </div>
        )}
        <p className="atlas-hint">Sürükle: kaydır · Tekerlek: yakınlaştır · Noktaya tıkla: kaydı aç</p>
      </div>
      <details className="atlas-table">
        <summary>Atlası tablo olarak gör</summary>
        <div className="table-wrap" style={{ marginTop: 10 }}>
          <table className="table">
            <thead><tr><th>Proje</th><th className="num">Kayıt</th></tr></thead>
            <tbody>{graph.hubs.map(([name, count]) => <tr key={name}><td>{name}</td><td className="num">{count}</td></tr>)}</tbody>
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

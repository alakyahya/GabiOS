import React, { createContext, useCallback, useContext, useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { AlertTriangle, CheckCircle2, Info, X, Inbox } from 'lucide-react';
import { agentKey, STATUSES, kindLabel } from '../lib/labels.js';
import { relative, fullDate } from '../lib/format.js';

export function Button({ variant, size, icon: Icon, children, className = '', busy, ...rest }) {
  const cls = ['btn', variant && `btn-${variant}`, size && `btn-${size}`, className].filter(Boolean).join(' ');
  return (
    <button type="button" className={cls} disabled={busy || rest.disabled} {...rest}>
      {busy ? <span className="spinner" aria-hidden="true" /> : Icon ? <Icon aria-hidden="true" /> : null}
      {children}
    </button>
  );
}

export function IconButton({ icon: Icon, label, pressed, className = '', ...rest }) {
  return (
    <button type="button" className={`icon-btn ${className}`} aria-label={label} title={label} aria-pressed={pressed} {...rest}>
      <Icon aria-hidden="true" />
    </button>
  );
}

export function Badge({ tone, dot, children, title }) {
  return <span className={`badge ${tone || ''}`} title={title}>{dot && <i className="dot" />}{children}</span>;
}

export function StatusBadge({ status }) {
  const info = STATUSES[status] || { label: status || 'Taslak', tone: '' };
  return <Badge tone={info.tone} dot>{info.label}</Badge>;
}

export function KindBadge({ kind }) {
  return <Badge tone="outline">{kindLabel(kind)}</Badge>;
}

export function Agent({ name, solid, children }) {
  if (!name) return null;
  return <span className={`agent ${solid ? 'solid' : ''}`} data-agent={agentKey(name)}>{children || name}</span>;
}

export function When({ value, prefix }) {
  if (!value) return null;
  return <time className="muted tnum" dateTime={String(value)} title={fullDate(value)}>{prefix}{relative(value)}</time>;
}

export function Kbd({ children }) {
  return <kbd className="kbd">{children}</kbd>;
}

export function Empty({ icon: Icon = Inbox, title, children, action, center }) {
  return (
    <div className={`empty ${center ? 'center' : ''}`}>
      <Icon aria-hidden="true" />
      {title && <strong>{title}</strong>}
      {children && <p>{children}</p>}
      {action}
    </div>
  );
}

export function Skeleton({ rows = 4 }) {
  return (
    <div className="list" aria-busy="true" aria-label="Yükleniyor">
      {Array.from({ length: rows }, (_, i) => (
        <div className="item" key={i} style={{ gridTemplateColumns: '1fr' }}>
          <div style={{ display: 'grid', gap: 7 }}>
            <div className="skeleton" style={{ width: `${55 + ((i * 17) % 35)}%` }} />
            <div className="skeleton" style={{ width: `${30 + ((i * 23) % 30)}%`, height: 9 }} />
          </div>
        </div>
      ))}
    </div>
  );
}

export function ErrorNotice({ error, onRetry }) {
  if (!error) return null;
  return (
    <div className="notice risk" role="alert">
      <AlertTriangle aria-hidden="true" />
      <div style={{ flex: 1 }}>{error.message || String(error)}</div>
      {onRetry && <Button size="sm" onClick={onRetry}>Tekrar dene</Button>}
    </div>
  );
}

export function Notice({ tone = '', icon: Icon = Info, children }) {
  return <div className={`notice ${tone}`}><Icon aria-hidden="true" /><div>{children}</div></div>;
}

export function Tabs({ value, onChange, items, label }) {
  const refs = useRef({});
  function onKey(event, index) {
    const dir = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0;
    if (!dir) return;
    const next = items[(index + dir + items.length) % items.length];
    onChange(next.value);
    refs.current[next.value]?.focus();
  }
  return (
    <div className="tabs" role="tablist" aria-label={label}>
      {items.map((item, index) => (
        <button key={item.value} ref={(el) => { refs.current[item.value] = el; }} role="tab" type="button" className="tab"
          aria-selected={value === item.value} tabIndex={value === item.value ? 0 : -1}
          onClick={() => onChange(item.value)} onKeyDown={(e) => onKey(e, index)}>
          {item.label}
          {item.count !== undefined && <span className="count">{item.count}</span>}
        </button>
      ))}
    </div>
  );
}

export function Segmented({ value, onChange, items, label }) {
  return (
    <div className="segmented" role="group" aria-label={label}>
      {items.map((item) => (
        <button key={item.value} type="button" aria-pressed={value === item.value} onClick={() => onChange(item.value)} title={item.title || item.label}>
          {item.icon && <item.icon aria-hidden="true" />}
          {item.label}
        </button>
      ))}
    </div>
  );
}

export function Chip({ pressed, count, children, ...rest }) {
  return (
    <button type="button" className="chip" aria-pressed={pressed} {...rest}>
      {children}{count !== undefined && <span className="count">{count}</span>}
    </button>
  );
}

export function Field({ label, hint, children }) {
  return <label className="field"><span>{label}</span>{children}{hint && <small>{hint}</small>}</label>;
}

export function Section({ title, label, actions, children, className = '' }) {
  return (
    <section className={`section ${className}`}>
      {(title || label || actions) && (
        <div className="section-head">
          {label ? <span className="label">{label}</span> : <h2>{title}</h2>}
          {title && !label && <span className="spacer" />}
          {actions}
        </div>
      )}
      {children}
    </section>
  );
}

/** Native modal dialog: focus trap, Escape and backdrop click come from the platform. */
export function Dialog({ open, onClose, title, children, footer, wide, className = '' }) {
  const ref = useRef(null);
  const headingId = useId();
  useLayoutEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);
  if (!open) return null;
  return (
    <dialog ref={ref} className={`dialog ${wide ? 'wide' : ''} ${className}`} aria-labelledby={headingId}
      onCancel={(e) => { e.preventDefault(); onClose(); }}
      onMouseDown={(e) => { if (e.target === ref.current) onClose(); }}>
      {title && (
        <div className="dialog-head">
          <h2 id={headingId}>{title}</h2>
          <IconButton icon={X} label="Kapat" onClick={onClose} />
        </div>
      )}
      {children}
      {footer && <div className="dialog-foot">{footer}</div>}
    </dialog>
  );
}

/** Two-step destructive action without a browser confirm(). */
export function ConfirmButton({ children, confirmLabel = 'Emin misin?', onConfirm, ...rest }) {
  const [armed, setArmed] = useState(false);
  useEffect(() => {
    if (!armed) return undefined;
    const timer = setTimeout(() => setArmed(false), 4000);
    return () => clearTimeout(timer);
  }, [armed]);
  return (
    <Button {...rest} variant={armed ? 'danger' : rest.variant} onClick={() => (armed ? (setArmed(false), onConfirm()) : setArmed(true))}>
      {armed ? confirmLabel : children}
    </Button>
  );
}

export function Popover({ anchor, open, onClose, children, align = 'start' }) {
  const ref = useRef(null);
  const [pos, setPos] = useState(null);
  useLayoutEffect(() => {
    if (!open || !anchor) return;
    const rect = anchor.getBoundingClientRect();
    const width = 240;
    const left = align === 'end' ? Math.max(8, rect.right - width) : Math.min(rect.left, innerWidth - width - 8);
    setPos({ top: Math.min(rect.bottom + 6, innerHeight - 80), left });
  }, [open, anchor, align]);
  useEffect(() => {
    if (!open) return undefined;
    const onDown = (e) => { if (!ref.current?.contains(e.target) && !anchor?.contains(e.target)) onClose(); };
    const onKey = (e) => { if (e.key === 'Escape') { onClose(); anchor?.focus(); } };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => { document.removeEventListener('mousedown', onDown); document.removeEventListener('keydown', onKey); };
  }, [open, anchor, onClose]);
  if (!open || !pos) return null;
  return <div ref={ref} className="popover" style={pos} role="menu">{children}</div>;
}

// ---- Toasts ------------------------------------------------------------------
const ToastContext = createContext(() => {});
export const useToast = () => useContext(ToastContext);

export function ToastProvider({ children }) {
  const [items, setItems] = useState([]);
  const push = useCallback((message, { tone = 'ok', action, timeout = 4200 } = {}) => {
    const id = Math.random().toString(36).slice(2);
    setItems((list) => [...list.slice(-3), { id, message, tone, action }]);
    setTimeout(() => setItems((list) => list.filter((t) => t.id !== id)), timeout);
  }, []);
  const icon = { ok: CheckCircle2, error: AlertTriangle, info: Info };
  return (
    <ToastContext.Provider value={push}>
      {children}
      <div className="toasts" role="status" aria-live="polite">
        {items.map((t) => {
          const Icon = icon[t.tone] || Info;
          return (
            <div key={t.id} className={`toast ${t.tone === 'error' ? 'error' : ''}`}>
              <Icon aria-hidden="true" />
              <span>{t.message}</span>
              {t.action && <button type="button" onClick={t.action.run}>{t.action.label}</button>}
            </div>
          );
        })}
      </div>
    </ToastContext.Provider>
  );
}

export function useDebounced(value, delay = 250) {
  const [current, setCurrent] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setCurrent(value), delay);
    return () => clearTimeout(timer);
  }, [value, delay]);
  return current;
}

/** Plain-text renderer: paragraphs, lists, code fences. No HTML from records is trusted. */
export function Prose({ text, className = 'prose' }) {
  const blocks = [];
  const lines = String(text || '').replace(/\r\n/g, '\n').split('\n');
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (line.startsWith('```')) {
      const body = [];
      i += 1;
      while (i < lines.length && !lines[i].startsWith('```')) body.push(lines[i++]);
      i += 1;
      blocks.push(<pre key={blocks.length}><code>{body.join('\n')}</code></pre>);
      continue;
    }
    if (/^\s*([-*•]|\d+[.)])\s+/.test(line)) {
      const ordered = /^\s*\d+[.)]\s+/.test(line);
      const items = [];
      while (i < lines.length && /^\s*([-*•]|\d+[.)])\s+/.test(lines[i])) items.push(lines[i++].replace(/^\s*([-*•]|\d+[.)])\s+/, ''));
      const Tag = ordered ? 'ol' : 'ul';
      blocks.push(<Tag key={blocks.length}>{items.map((item, n) => <li key={n}>{inline(item)}</li>)}</Tag>);
      continue;
    }
    if (/^#{1,4}\s+/.test(line)) {
      blocks.push(<h3 key={blocks.length}>{inline(line.replace(/^#{1,4}\s+/, ''))}</h3>);
      i += 1;
      continue;
    }
    if (!line.trim()) { i += 1; continue; }
    const para = [];
    while (i < lines.length && lines[i].trim() && !lines[i].startsWith('```') && !/^\s*([-*•]|\d+[.)])\s+/.test(lines[i]) && !/^#{1,4}\s+/.test(lines[i])) para.push(lines[i++]);
    blocks.push(<p key={blocks.length}>{inline(para.join('\n'))}</p>);
  }
  return <div className={className}>{blocks}</div>;
}

function inline(text) {
  const parts = String(text).split(/(`[^`]+`|\*\*[^*]+\*\*)/g);
  return parts.map((part, i) => {
    if (part.startsWith('`') && part.endsWith('`')) return <code key={i}>{part.slice(1, -1)}</code>;
    if (part.startsWith('**') && part.endsWith('**')) return <strong key={i}>{part.slice(2, -2)}</strong>;
    return part.split('\n').flatMap((seg, n) => (n ? [<br key={`${i}-${n}`} />, seg] : [seg]));
  });
}

/** One broken screen must not blank the whole app. */
export class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }
  static getDerivedStateFromError(error) {
    return { error };
  }
  componentDidUpdate(previous) {
    if (previous.resetKey !== this.props.resetKey && this.state.error) this.setState({ error: null });
  }
  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="page narrow">
        <div className="notice risk" role="alert">
          <AlertTriangle aria-hidden="true" />
          <div style={{ display: 'grid', gap: 6 }}>
            <strong>Bu ekran açılırken bir hata oluştu.</strong>
            <span className="mono" style={{ overflowWrap: 'anywhere' }}>{String(this.state.error?.message || this.state.error)}</span>
            <span><button type="button" className="btn btn-sm" onClick={() => this.setState({ error: null })}>Tekrar dene</button></span>
          </div>
        </div>
      </div>
    );
  }
}

import React, { useEffect, useMemo, useRef, useState } from 'react';
import { ArrowLeft, Search, Copy, FileStack, BookmarkPlus, ChevronDown } from 'lucide-react';
import { useQuery } from '../../lib/store.js';
import { Link, useLocation } from '../../lib/router.js';
import { fullDate, time, shortDate, num, dayKey } from '../../lib/format.js';
import { Agent, Prose, Skeleton, ErrorNotice, IconButton, Badge, Button, useToast, useDebounced } from '../../ui/index.jsx';
import { openComposer } from '../../shell/ui-state.js';
import { agentKey } from '../../lib/labels.js';

const PAGE = 60;

export function ConversationPage({ hash }) {
  const location = useLocation();
  const target = Number(location.search.get('tur') ?? -1);
  const toast = useToast();
  const { data, loading, error, reload } = useQuery(`conversations/${hash}`, `/api/conversations/${hash}`, { timeout: 30000 });
  const [filter, setFilter] = useState('');
  const q = useDebounced(filter.trim().toLocaleLowerCase('tr-TR'), 200);
  const [windowStart, setWindowStart] = useState(null);
  const scroller = useRef(null);

  const turns = data?.turns || [];
  const matches = useMemo(() => (q ? turns.map((t, i) => (t.text.toLocaleLowerCase('tr-TR').includes(q) ? i : -1)).filter((i) => i >= 0) : []), [turns, q]);
  const start = windowStart ?? (target >= 0 ? Math.max(0, target - 10) : Math.max(0, turns.length - PAGE));
  const visible = q ? matches.map((i) => [i, turns[i]]) : turns.slice(start, start + PAGE + (windowStart === null && target >= 0 ? 40 : 0)).map((t, n) => [start + n, t]);

  useEffect(() => {
    if (!data || target < 0) return;
    requestAnimationFrame(() => document.getElementById(`turn-${target}`)?.scrollIntoView({ block: 'center' }));
  }, [data, target]);

  if (loading) return <div className="page narrow"><Skeleton rows={8} /></div>;
  if (error) return <div className="page narrow"><ErrorNotice error={error} onRetry={reload} /></div>;
  if (!data) return null;
  const users = turns.filter((t) => t.role === 'user').length;
  const first = turns.find((t) => t.time)?.time;
  const last = [...turns].reverse().find((t) => t.time)?.time;
  return (
    <div className="page narrow reader" ref={scroller}>
      <header className="page-head">
        <div className="crumbs"><Link to="/arsiv"><ArrowLeft size={12} /> Konuşmalar</Link></div>
        <h1 style={{ fontSize: 'var(--t-xl)' }}>{data.title || 'Konuşma'}</h1>
        <div className="project-facts">
          <Agent name={data.agent} solid />
          {data.project && <Link to={`/arsiv?proje=${encodeURIComponent(data.project)}`} className="link">{data.project}</Link>}
          <span>{num(turns.length)} mesaj · {num(users)} senden</span>
          {first && <span>{fullDate(first)}{last && dayKey(last) !== dayKey(first) ? ` → ${shortDate(last)}` : ''}</span>}
          {!data.complete && <Badge tone="warn" title="Kaynak dosyada okunamayan satırlar vardı">Kısmi kaynak</Badge>}
        </div>
        {data.cwd && <span className="mono muted" style={{ overflowWrap: 'anywhere' }}>{data.cwd}</span>}
      </header>
      <div className="reader-tools">
        <div className="search-input" style={{ flex: 1 }}>
          <Search aria-hidden="true" />
          <input className="input" id="reader-filter" placeholder="Bu konuşmada ara" value={filter} onChange={(e) => setFilter(e.target.value)} />
        </div>
        {q && <span className="count">{matches.length} eşleşme</span>}
      </div>
      {!q && start > 0 && <Button size="sm" variant="quiet" icon={ChevronDown} style={{ transform: 'none' }} onClick={() => setWindowStart(Math.max(0, start - PAGE))}>Önceki {Math.min(PAGE, start)} mesajı göster</Button>}
      <ol className="turns">
        {visible.map(([index, turn]) => (
          <li key={index} id={`turn-${index}`} className={`turn ${turn.role}`} data-agent={turn.role === 'assistant' ? agentKey(data.agent) : 'self'} data-target={index === target}>
            <div className="turn-head">
              <span className="turn-who">{turn.role === 'user' ? (turn.source_origin?.kind === 'agent_task' ? 'Otomatik görev' : 'Sen') : data.agent}</span>
              <span className="turn-time tnum" title={fullDate(turn.time)}>{time(turn.time)}</span>
              <span className="rid">#{index}</span>
              <span className="turn-actions">
                <IconButton icon={Copy} label="Metni kopyala" onClick={async () => { try { await navigator.clipboard.writeText(turn.text); toast('Kopyalandı'); } catch { toast('Kopyalanamadı', { tone: 'error' }); } }} />
                {turn.role === 'user' && <IconButton icon={BookmarkPlus} label="Bundan hafıza kaydı oluştur" onClick={() => openComposer('record', { title: turn.text.slice(0, 100), body: turn.text, project: data.project || 'Genel' })} />}
              </span>
            </div>
            {turn.attachments?.length > 0 && <span className="muted" style={{ fontSize: 12 }}><FileStack size={12} /> {turn.attachments.length} ek</span>}
            <Prose text={turn.text.length > 12000 ? `${turn.text.slice(0, 12000)}\n\n… (mesajın kalanı ${num(turn.text.length - 12000)} karakter)` : turn.text} className={turn.role === 'user' ? 'prose user-text' : 'prose'} />
          </li>
        ))}
      </ol>
      {!q && start + PAGE + (windowStart === null && target >= 0 ? 40 : 0) < turns.length && <Button size="sm" variant="quiet" onClick={() => setWindowStart(start + PAGE)}>Sonraki mesajlar</Button>}
      {data.sources?.length > 0 && (
        <details className="reader-sources">
          <summary>Kaynak dosyalar ({data.sources.length})</summary>
          <ul>{data.sources.map((s) => <li key={s.path + s.selector} className="mono">{s.path}{s.selector ? ` · ${s.selector}` : ''}</li>)}</ul>
        </details>
      )}
    </div>
  );
}

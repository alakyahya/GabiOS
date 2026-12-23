import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  Search, Sun, FolderKanban, Library, Archive, Activity, Plus, FileText, MessageSquare, User, CheckSquare, BookOpen, Folder,
  Moon, Inbox, Network, HardDrive, Bot, ListFilter, CornerDownLeft, ArrowUpDown, Calendar,
} from 'lucide-react';
import { useQuery } from '../lib/store.js';
import { at } from '../lib/data.js';
import { post } from '../lib/api.js';
import { navigate } from '../lib/router.js';
import { dayKey, shortDate } from '../lib/format.js';
import { Kbd, useDebounced, useToast } from '../ui/index.jsx';
import { closePalette, openComposer, openPanel } from './ui-state.js';
import { setPrefs, effectiveTheme, usePrefs } from './prefs.js';

const KIND_ICON = { record: FileText, conversation: MessageSquare, person: User, task: CheckSquare, journal: BookOpen, project: Folder, file: FileText };
const KINDS = ['record', 'project', 'task', 'person', 'journal', 'conversation', 'file'];
const KIND_LABEL = { record: 'Hafıza kayıtları', conversation: 'Konuşmalar', person: 'Kişiler', task: 'İşler', journal: 'Günlük', project: 'Projeler', file: 'Dosyalar' };
const folderOf = (path) => path.split(/[\\/]/).slice(-4, -1).join(' › ');

export function CommandPalette() {
  const toast = useToast();
  const prefs = usePrefs();
  const [query, setQuery] = useState('');
  const [active, setActive] = useState(0);
  const listRef = useRef(null);
  const dialogRef = useRef(null);
  const q = useDebounced(query.trim(), 90);
  const { data: results, refreshing } = useQuery(q.length > 1 ? at.search(q) : null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (dialog && !dialog.open) dialog.showModal();
  }, []);

  const commands = useMemo(() => {
    const dark = effectiveTheme(prefs.theme) === 'dark';
    const all = [
      { group: 'Git', icon: Sun, label: 'Bugün', run: () => navigate('/') },
      { group: 'Git', icon: Calendar, label: 'Dünü aç', run: () => navigate(`/gun/${dayKey(Date.now() - 864e5)}`) },
      { group: 'Git', icon: Inbox, label: 'Hafıza · gelen kutusu', run: () => navigate('/hafiza') },
      { group: 'Git', icon: Library, label: 'Hafıza · tüm kayıtlar', run: () => navigate('/hafiza/kayitlar') },
      { group: 'Git', icon: Network, label: 'Hafıza · bağlantı atlası', run: () => navigate('/hafiza/atlas') },
      { group: 'Git', icon: FolderKanban, label: 'Projeler', run: () => navigate('/projeler') },
      { group: 'Git', icon: CheckSquare, label: 'Tüm işler panosu', run: () => navigate('/projeler/isler') },
      { group: 'Git', icon: MessageSquare, label: 'Arşiv · konuşmalar', run: () => navigate('/arsiv') },
      { group: 'Git', icon: FileText, label: 'Arşiv · dosyalar', run: () => navigate('/arsiv/dosyalar') },
      { group: 'Git', icon: User, label: 'Arşiv · kişiler', run: () => navigate('/arsiv/kisiler') },
      { group: 'Git', icon: Archive, label: 'Arşiv · arşivlenenler', run: () => navigate('/arsiv/arsivlenenler') },
      { group: 'Git', icon: Bot, label: 'Sistem · ajanlar', run: () => navigate('/sistem') },
      { group: 'Git', icon: Activity, label: 'Sistem · hafıza sağlığı', run: () => navigate('/sistem/saglik') },
      { group: 'Git', icon: HardDrive, label: 'Sistem · depolama', run: () => navigate('/sistem/depolama') },
      { group: 'Oluştur', icon: Plus, label: 'Yeni hafıza kaydı', run: () => openComposer('record') },
      { group: 'Oluştur', icon: CheckSquare, label: 'Yeni iş', run: () => openComposer('task') },
      { group: 'Oluştur', icon: Folder, label: 'Yeni proje', run: () => openComposer('project') },
      { group: 'Oluştur', icon: BookOpen, label: 'Bugüne günlük notu', run: () => openComposer('journal') },
      { group: 'Oluştur', icon: User, label: 'Yeni kişi', run: () => openComposer('person') },
      { group: 'Eylem', icon: dark ? Sun : Moon, label: dark ? 'Açık temaya geç' : 'Koyu temaya geç', run: () => setPrefs({ theme: dark ? 'light' : 'dark' }) },
      { group: 'Eylem', icon: ListFilter, label: 'Gelen kutusunu yeniden ayıkla', run: async () => {
        const r = await post('/api/v3/triage/run');
        toast(r.pending ? `${r.pending} aday ayıklandı: ${r.approve || 0} onay, ${r.dismiss || 0} arşiv, ${r.review || 0} sana kaldı` : 'Ayıklanacak yeni aday yok');
      } },
    ];
    const needle = query.trim().toLocaleLowerCase('tr-TR');
    return needle ? all.filter((c) => c.label.toLocaleLowerCase('tr-TR').includes(needle)) : all;
  }, [query, prefs.theme, toast]);

  // Grouped by kind; the kind with the best match comes first.
  const found = q.length > 1 ? results?.items || [] : [];
  const best = (kind) => Math.max(...found.filter((item) => item.kind === kind).map((item) => item.score));
  const order = Object.fromEntries(KINDS.map((kind, n) => [kind, best(kind) - n / 1000]));
  const ranked = [...found].sort((a, b) => order[b.kind] - order[a.kind] || b.score - a.score);
  const searchRows = ranked.map((item) => ({
    group: KIND_LABEL[item.kind],
    icon: KIND_ICON[item.kind] || FileText,
    label: item.title,
    sub: (item.kind === 'file' ? [folderOf(item.path)]
      : item.kind === 'conversation' ? [item.project, item.agent, item.created && shortDate(item.created), item.matches > 1 && `${item.matches} mesajda`]
        : [item.kind !== 'project' && item.project]).filter(Boolean).join(' · '),
    preview: item.preview,
    run: () => {
      if (item.kind === 'record') openPanel('record', item.id);
      else if (item.kind === 'task') openPanel('task', item.id);
      else if (item.kind === 'person') openPanel('person', item.id);
      else if (item.kind === 'project') navigate(`/projeler/${item.id}`);
      else if (item.kind === 'journal') navigate(`/gun/${item.event_date || dayKey()}`);
      else if (item.kind === 'conversation') navigate(`/arsiv/konusma/${item.conversation}?tur=${item.turn}`);
      else if (item.kind === 'file') openPanel('file', item.id);
    },
  }));
  const rows = [...searchRows, ...commands.slice(0, q.length > 1 ? 6 : commands.length)];

  useEffect(() => { setActive(0); }, [q, query]);
  useEffect(() => {
    listRef.current?.querySelector('[data-active="true"]')?.scrollIntoView({ block: 'nearest' });
  }, [active]);

  async function run(row) {
    closePalette();
    try { await row.run(); } catch (error) { toast(error.message, { tone: 'error' }); }
  }
  function onKey(event) {
    if (event.key === 'ArrowDown') { event.preventDefault(); setActive((a) => Math.min(a + 1, rows.length - 1)); }
    if (event.key === 'ArrowUp') { event.preventDefault(); setActive((a) => Math.max(a - 1, 0)); }
    if (event.key === 'Enter' && rows[active]) { event.preventDefault(); run(rows[active]); }
  }

  let lastGroup = null;
  return (
    <dialog ref={dialogRef} className="dialog palette" aria-label="Komut paleti"
      onCancel={(e) => { e.preventDefault(); closePalette(); }}
      onMouseDown={(e) => { if (e.target === dialogRef.current) closePalette(); }}>
      <div className="palette-input">
        <Search aria-hidden="true" />
        <input autoFocus id="palette-query" value={query} onChange={(e) => setQuery(e.target.value)} onKeyDown={onKey}
          placeholder="Kayıt, konuşma, dosya ara ya da bir komut yaz" aria-label="Ara" role="combobox" aria-expanded="true" aria-controls="palette-list"
          aria-activedescendant={rows[active] ? `palette-row-${active}` : undefined} />
        {refreshing && <span className="spinner" aria-label="Aranıyor" />}
      </div>
      <div className="palette-list" ref={listRef} id="palette-list" role="listbox">
        {q.length > 1 && !refreshing && searchRows.length === 0 && <div className="empty"><strong>“{q}” için sonuç yok</strong><p>Farklı bir kelime dene; aramada Türkçe ekler kendiliğinden yok sayılır.</p></div>}
        {rows.map((row, index) => {
          const header = row.group !== lastGroup ? <div className="palette-group label" key={`g-${row.group}`}>{row.group}</div> : null;
          lastGroup = row.group;
          return (
            <React.Fragment key={`${row.group}-${index}`}>
              {header}
              <button type="button" className="palette-row" id={`palette-row-${index}`} role="option" aria-selected={index === active}
                data-active={index === active} onMouseMove={() => setActive(index)} onClick={() => run(row)}>
                <row.icon aria-hidden="true" />
                <span className="item-main">
                  <span className="item-title">{row.label}</span>
                  {(row.sub || row.preview) && <span className="item-sub">{[row.sub, row.preview].filter(Boolean).join(' — ')}</span>}
                </span>
                {index === active && <CornerDownLeft size={14} className="muted" />}
              </button>
            </React.Fragment>
          );
        })}
      </div>
      <div className="palette-foot">
        <span><ArrowUpDown size={12} /> gezin</span><span><Kbd>Enter</Kbd> aç</span><span><Kbd>Esc</Kbd> kapat</span>
      </div>
    </dialog>
  );
}

import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Check, Plus } from 'lucide-react';
import { useQuery } from '../../lib/store.js';
import { at } from '../../lib/data.js';
import { post } from '../../lib/api.js';
import { num } from '../../lib/format.js';
import { Popover } from '../../ui/index.jsx';

const fold = (text) => text.toLocaleLowerCase('tr-TR').trim();

/** How a project answers to what somebody types: true for its name, the other name when it goes by that one, too; else false. */
export function answersTo(project, query) {
  const wanted = fold(query);
  if (!wanted || fold(project.title).includes(wanted)) return true;
  return (project.aliases || []).find((name) => fold(name).includes(wanted)) || false;
}

/** Say where the conversations belong that `which` answers with; from then on nobody else decides that. What they had started goes
    with them. */
export async function moveConversations(which, choice, toast) {
  const fails = (error) => toast(error.message, { tone: 'error' });
  try {
    const hashes = await which();
    const { project, followed, change } = await post(`${at.projectStats}/choose`, { conversations: hashes, project: choice.name });
    const what = hashes.length > 1 ? `${num(hashes.length)} konuşma` : 'Konuşma';
    const others = followed ? `, ${num(followed)} bağlı konuşma da onunla gitti` : '';
    toast((project ? `${what} “${project}” projesine bağlandı` : `${what} projesiz olarak işaretlendi`) + others, { timeout: 9000, action: {
      label: 'Geri al', run: () => post(`${at.projectStats}/choose/${change}/undo`).then(() => toast('Geri alındı'), fails) } });
  } catch (error) { fails(error); }
}

/** The list of projects to pick one from. `none` offers to pick no project, `fresh` to make one of the name that was typed. */
export function ChooseProject({ anchor, open, onClose, align, onPick, note, current, without, none, fresh }) {
  const { data } = useQuery(open ? at.projects : null);
  const [query, setQuery] = useState('');
  const [active, setActive] = useState(0);
  const list = useRef(null);
  useEffect(() => { if (open) { setQuery(''); setActive(0); } }, [open]);
  const choices = useMemo(() => {
    const projects = (data?.items || []).filter((p) => p.id !== without);
    const found = projects.map((p) => ({ name: p.title, project: p, match: answersTo(p, query) })).filter((c) => c.match).sort((a, b) => a.name.localeCompare(b.name, 'tr'));
    const known = projects.some((p) => [p.title, ...(p.aliases || [])].some((name) => fold(name) === fold(query)));
    return [
      ...(none && !query.trim() ? [{ name: '', label: 'Hiçbir projeye ait değil' }] : []),
      ...found,
      ...(fresh && query.trim() && !known ? [{ name: query.trim(), label: `“${query.trim()}” adıyla yeni proje`, fresh: true }] : []),
    ];
  }, [data, query, without, none, fresh]);
  useEffect(() => { list.current?.querySelector('[data-active="true"]')?.scrollIntoView({ block: 'nearest' }); }, [active]);

  function onKey(event) {
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (step) { event.preventDefault(); setActive((a) => Math.max(0, Math.min(choices.length - 1, a + step))); }
    if (event.key === 'Enter' && choices[active]) { event.preventDefault(); onPick(choices[active]); }
  }
  return (
    <Popover anchor={anchor} open={open} onClose={onClose} align={align} role="dialog" label="Proje seç" className="choose">
      {note && <p className="choose-note">{note}</p>}
      <input className="input" id="choose-project" autoFocus placeholder="Proje adı" aria-label="Proje ara" autoComplete="off" value={query}
        onChange={(e) => { setQuery(e.target.value); setActive(0); }} onKeyDown={onKey} role="combobox" aria-expanded="true" aria-controls="choose-list" />
      <div className="choose-list" id="choose-list" role="listbox" ref={list}>
        {choices.map((c, index) => (
          <button key={c.project?.id || c.label} type="button" className="menu-item" role="option" aria-selected={c.name === current} data-active={index === active}
            onMouseMove={() => setActive(index)} onClick={() => onPick(c)}>
            {c.fresh && <Plus aria-hidden="true" />}
            <span className="item-main"><span className="item-title">{c.label || c.name}</span>{typeof c.match === 'string' && <span className="item-sub">{c.match}</span>}</span>
            {c.name === current && <Check aria-hidden="true" className="choose-current" />}
          </button>
        ))}
        {data && !choices.length && <p className="choose-note">Bu adda bir proje yok.</p>}
      </div>
    </Popover>
  );
}

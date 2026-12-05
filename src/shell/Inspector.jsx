import React, { useEffect, useRef } from 'react';
import { X, Maximize2 } from 'lucide-react';
import { IconButton } from '../ui/index.jsx';
import { navigate } from '../lib/router.js';
import { closePanel } from './ui-state.js';
import { RecordPanel } from '../screens/memory/RecordPanel.jsx';
import { TaskPanel } from '../screens/projects/TaskPanel.jsx';
import { PersonPanel } from '../screens/archive/PersonPanel.jsx';
import { FilePanel } from '../screens/archive/FilePanel.jsx';
import { DayPanel } from '../screens/today/DayPanel.jsx';

const TITLES = { record: 'Hafıza kaydı', task: 'İş', person: 'Kişi', file: 'Dosya', day: 'Gün' };

export function Inspector({ panel }) {
  const ref = useRef(null);
  useEffect(() => {
    const onKey = (event) => {
      if (event.key === 'Escape' && !document.querySelector('dialog[open]') && !event.defaultPrevented) closePanel();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);
  useEffect(() => { ref.current?.scrollTo({ top: 0 }); }, [panel.type, panel.id]);
  const body = {
    record: <RecordPanel id={panel.id} />,
    task: <TaskPanel id={panel.id} />,
    person: <PersonPanel id={panel.id} />,
    file: <FilePanel path={panel.id} />,
    day: <DayPanel day={panel.id} />,
  }[panel.type];
  return (
    <>
      <div className="inspector-scrim" onClick={closePanel} aria-hidden="true" />
      <aside className="inspector" aria-label={TITLES[panel.type] || 'Ayrıntı'}>
        <div className="inspector-head">
          <span className="label">{TITLES[panel.type] || 'Ayrıntı'}</span>
          {panel.type === 'record' && <IconButton icon={Maximize2} label="Kayıtlar listesinde aç" onClick={() => navigate(`/hafiza/kayitlar?panel=record:${panel.id}`)} />}
          <IconButton icon={X} label="Paneli kapat (Esc)" onClick={closePanel} />
        </div>
        <div className="inspector-body" ref={ref} key={`${panel.type}:${panel.id}`}>
          {body || <p className="muted">Bu ayrıntı türü tanınmadı.</p>}
        </div>
      </aside>
    </>
  );
}

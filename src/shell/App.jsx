import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Search, Moon, SunMedium, Settings, Plus, ChevronDown } from 'lucide-react';
import { useLocation, Link, navigate } from '../lib/router.js';
import { match } from '../lib/match.js';
import { at } from '../lib/data.js';
import { useLive, useQuery } from '../lib/store.js';
import { dayKey, num, relative } from '../lib/format.js';
import { ToastProvider, IconButton, Kbd, Button, ErrorBoundary, Popover } from '../ui/index.jsx';
import { AREAS, areaFor, parsePanel } from './nav.js';
import { usePrefs, setPrefs, effectiveTheme } from './prefs.js';
import { wear } from './daylight.js';
import { setOwnerName } from '../lib/labels.js';
import { openPalette, openComposer, useUi } from './ui-state.js';
import { Inspector } from './Inspector.jsx';
import { CommandPalette } from './Palette.jsx';
import { Composer } from './Composer.jsx';
import { Today } from '../screens/today/Today.jsx';
import { CalendarMonth } from '../screens/today/CalendarMonth.jsx';
import { Projects } from '../screens/projects/Projects.jsx';
import { ProjectDetail } from '../screens/projects/ProjectDetail.jsx';
import { TaskBoardPage } from '../screens/projects/TaskBoard.jsx';
import { Memory } from '../screens/memory/Memory.jsx';
import { Archive } from '../screens/archive/Archive.jsx';
import { ConversationPage } from '../screens/archive/Conversation.jsx';
import { System } from '../screens/system/System.jsx';

const ROUTES = [
  ['/', () => <Today />],
  ['/gun/:day', ({ day }) => <Today day={day} />],
  ['/takvim', () => <CalendarMonth />],
  ['/projeler', () => <Projects />],
  ['/projeler/isler', () => <TaskBoardPage />],
  ['/projeler/:id', ({ id }) => <ProjectDetail id={id} />],
  ['/hafiza', () => <Memory tab="inbox" />],
  ['/hafiza/kayitlar', () => <Memory tab="records" />],
  ['/hafiza/atlas', () => <Memory tab="atlas" />],
  ['/arsiv', () => <Archive tab="conversations" />],
  ['/arsiv/konusma/:hash', ({ hash }) => <ConversationPage hash={hash} />],
  ['/arsiv/dosyalar', () => <Archive tab="files" />],
  ['/arsiv/kisiler', () => <Archive tab="people" />],
  ['/arsiv/arsivlenenler', () => <Archive tab="archived" />],
  ['/sistem', () => <System tab="agents" />],
  ['/sistem/kahya', () => <System tab="steward" />],
  ['/sistem/saglik', () => <System tab="health" />],
  ['/sistem/depolama', () => <System tab="storage" />],
  ['/sistem/kaynaklar', () => <System tab="sources" />],
  ['/sistem/ayarlar', () => <System tab="settings" />],
];

function resolve(path) {
  for (const [pattern, render] of ROUTES) {
    const params = match(pattern, path);
    if (params) return render(params);
  }
  return <NotFound />;
}

function NotFound() {
  return (
    <div className="page narrow">
      <div className="page-head"><h1>Bu sayfa yok</h1><p>Adres değişmiş olabilir. Ana sayfaya dönüp oradan devam et.</p></div>
      <div><Button variant="primary" onClick={() => navigate('/')}>Bugün'e dön</Button></div>
    </div>
  );
}

function Wordmark() {
  return <Link to="/" className="wordmark" aria-label="GabiOS ana sayfa">GabiOS</Link>;
}

function LiveState() {
  const { lost, status } = useLive();
  if (lost) return <div className="live down"><span className="pulse" /><span>Servis bağlantısı yok · yeniden deneniyor</span></div>;
  if (status?.running) {
    const progress = status.sources_total ? ` ${num(status.sources_done)}/${num(status.sources_total)}` : '';
    return <div className="live busy" title={status.phase}><span className="pulse" /><span>Taranıyor{progress}</span></div>;
  }
  if (status?.watching) return <div className="live" title="Yeni konuşmalar birkaç saniye içinde okunur"><span className="pulse" /><span>Güncel</span></div>;
  return <div className="live" title="Kaynaklar iki dakikada bir kontrol edilir"><span className="pulse" /><span>{status?.last_scan ? `Güncel · ${relative(status.last_scan)}` : status ? 'Hazır' : ''}</span></div>;
}

function ThemeToggle() {
  const prefs = usePrefs();
  const dark = effectiveTheme(prefs.theme) === 'dark';
  return <IconButton icon={dark ? SunMedium : Moon} label={dark ? 'Açık temaya geç' : 'Koyu temaya geç'} onClick={() => setPrefs({ theme: dark ? 'light' : 'dark' })} />;
}

/** The coloured strip at the top: areas, pinned projects, search and the state of the service. */
function Band({ path, overview }) {
  const counts = overview?.counts || {};
  const badge = {
    memory: counts.review && { n: counts.review, title: 'incelemeni bekleyen kayıt' },
    projects: counts.open_tasks && { n: counts.open_tasks, title: 'açık iş' },
  };
  return (
    <header className="band">
      <Wordmark />
      <nav className="band-nav" aria-label="Ana gezinme">
        {AREAS.map((area) => (
          <Link key={area.key} to={area.path} aria-current={areaFor(path)?.key === area.key ? 'page' : undefined}>
            {area.label}
            {badge[area.key] ? <sup title={`${num(badge[area.key].n)} ${badge[area.key].title}`}>{num(badge[area.key].n)}</sup> : null}
          </Link>
        ))}
      </nav>
      <PinnedProjects path={path} />
      <div className="band-tools">
        <LiveState />
        <button type="button" className="band-search" onClick={openPalette} aria-label="Ara, git, oluştur">
          <Search aria-hidden="true" /><span>Ara</span><Kbd>Ctrl K</Kbd>
        </button>
        <button type="button" className="band-new" onClick={() => openComposer('record')} aria-label="Yeni kayıt"><Plus aria-hidden="true" /><span>Yeni kayıt</span></button>
        <ThemeToggle />
        <IconButton icon={Settings} label="Ayarlar" className="band-settings" onClick={() => navigate('/sistem/ayarlar')} />
      </div>
    </header>
  );
}

function PinnedProjects({ path }) {
  const prefs = usePrefs();
  const button = useRef(null);
  const [open, setOpen] = useState(false);
  const wanted = prefs.pinnedProjects.length > 0;
  const { data: projects } = useQuery(wanted ? at.projects : null);
  const pinned = (projects?.items || []).filter((p) => prefs.pinnedProjects.includes(p.id));
  useEffect(() => { setOpen(false); }, [path]);
  const close = useCallback(() => setOpen(false), []);
  if (!pinned.length) return null;
  return (
    <>
      <button type="button" ref={button} className="band-pins" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen((o) => !o)}>Sabitlenenler <ChevronDown aria-hidden="true" /></button>
      <Popover anchor={button.current} open={open} onClose={close}>
        {pinned.map((p) => <Link key={p.id} to={`/projeler/${p.id}`} className="menu-item" role="menuitem" aria-current={path === `/projeler/${p.id}` ? 'page' : undefined}>{p.title}</Link>)}
      </Popover>
    </>
  );
}

/** The interface takes its colour from the drawing on screen, or else from the latest one. */
function useDaylight(path) {
  const day = match('/gun/:day', path)?.day;
  const { data } = useQuery(at.art(day || dayKey()), { keepPrevious: false });
  const palette = data?.art?.palette?.length ? data.art.palette : data?.last?.palette;
  useEffect(() => { if (palette) wear(palette, !day); }, [palette?.join(), day]); // eslint-disable-line
}

function MobileBar({ path, overview }) {
  const review = overview?.counts?.review;
  return (
    <nav className="mobile-bar" aria-label="Ana gezinme">
      {AREAS.map((area) => (
        <Link key={area.key} to={area.path} aria-current={areaFor(path)?.key === area.key ? 'page' : undefined}>
          <area.icon aria-hidden="true" />{area.label}
          {area.key === 'memory' && review ? <i className="dot" aria-label={`${review} kayıt incelemede`} /> : null}
        </Link>
      ))}
    </nav>
  );
}

function Shell() {
  const location = useLocation();
  const ui = useUi();
  const { data: overview } = useQuery(at.overview);
  setOwnerName(overview?.owner_name);
  const panel = parsePanel(location.search.get('panel'));
  useDaylight(location.path);

  useEffect(() => {
    const onKey = (event) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        openPalette();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);
  useEffect(() => {
    document.title = `${areaFor(location.path)?.label || 'Bu sayfa yok'} · GabiOS`;
  }, [location.path]);

  return (
    <div className={`app ${panel ? 'with-inspector' : ''}`}>
      <a className="sr-only" href="#main">İçeriğe geç</a>
      <Band path={location.path} overview={overview} />
      <main className="main" id="main"><ErrorBoundary resetKey={location.path}>{resolve(location.path)}</ErrorBoundary></main>
      {panel && <ErrorBoundary resetKey={location.search.get('panel')}><Inspector panel={panel} /></ErrorBoundary>}
      <MobileBar path={location.path} overview={overview} />
      {ui.palette && <CommandPalette />}
      {ui.composer && <Composer {...ui.composer} />}
    </div>
  );
}

export function App() {
  return <ToastProvider><Shell /></ToastProvider>;
}

import React, { useEffect } from 'react';
import { Search, Moon, SunMedium, Settings, Plus, Pin } from 'lucide-react';
import { useLocation, match, Link, navigate } from '../lib/router.js';
import { connectLive, useLive, useQuery } from '../lib/store.js';
import { num, relative } from '../lib/format.js';
import { ToastProvider, IconButton, Kbd, Button, ErrorBoundary } from '../ui/index.jsx';
import { AREAS, areaFor, parsePanel } from './nav.js';
import { usePrefs, setPrefs, effectiveTheme } from './prefs.js';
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
  return <Link to="/" className="wordmark" aria-label="GabiOS ana sayfa"><b>Gabi</b><i>OS</i></Link>;
}

function LiveState({ overview }) {
  const live = useLive();
  const status = live.status || overview?.status || {};
  if (!live.connected && live.version) return <div className="live down"><span className="pulse" /><span>Servis bağlantısı yok · yeniden deneniyor</span></div>;
  if (status.running) {
    const progress = status.sources_total ? ` ${num(status.sources_done)}/${num(status.sources_total)}` : '';
    return <div className="live busy" title={status.phase}><span className="pulse" /><span>Taranıyor{progress}</span></div>;
  }
  return <div className="live" title="Kaynaklar yaklaşık 30 saniyede bir kontrol edilir"><span className="pulse" /><span>{status.last_scan ? `Güncel · ${relative(status.last_scan)}` : 'Hazır'}</span></div>;
}

function ThemeToggle() {
  const prefs = usePrefs();
  const dark = effectiveTheme(prefs.theme) === 'dark';
  return <IconButton icon={dark ? SunMedium : Moon} label={dark ? 'Açık temaya geç' : 'Koyu temaya geç'} onClick={() => setPrefs({ theme: dark ? 'light' : 'dark' })} />;
}

function Sidebar({ path, overview }) {
  const counts = overview?.counts || {};
  const prefs = usePrefs();
  const { data: projects } = useQuery('v2/projects', '/api/v2/projects');
  const pinned = (projects?.items || []).filter((p) => prefs.pinnedProjects.includes(p.id));
  const badge = { memory: counts.review, projects: counts.open_tasks };
  return (
    <aside className="side" aria-label="Ana gezinme">
      <Wordmark />
      <button type="button" className="side-search" onClick={openPalette}>
        <Search aria-hidden="true" /><span>Ara, git, oluştur</span><Kbd>Ctrl K</Kbd>
      </button>
      <div className="side-scroll">
        <nav className="nav">
          {AREAS.map((area) => (
            <Link key={area.key} to={area.path} className="nav-item" aria-current={areaFor(path).key === area.key ? 'page' : undefined}>
              <area.icon aria-hidden="true" />
              <span>{area.label}</span>
              {badge[area.key] ? <span className={`count ${area.key === 'memory' ? 'attention' : ''}`} title={area.key === 'memory' ? 'İncelemeni bekleyen kayıt' : 'Açık iş'}>{num(badge[area.key])}</span> : <span />}
            </Link>
          ))}
        </nav>
        <div className="side-group">
          <span className="label">Sabitlenen projeler</span>
          {pinned.length ? pinned.map((p) => (
            <Link key={p.id} to={`/projeler/${p.id}`} className="pin" aria-current={path === `/projeler/${p.id}` ? 'page' : undefined}>
              <span className="glyph" aria-hidden="true">{p.title.slice(0, 1).toLocaleUpperCase('tr-TR')}</span>
              <span>{p.title}</span>
            </Link>
          )) : <p className="muted" style={{ fontSize: 12, padding: '0 9px' }}><Pin size={11} style={{ display: 'inline', verticalAlign: -1 }} /> Proje sayfasından sabitleyebilirsin.</p>}
        </div>
      </div>
      <div className="side-foot">
        <Button variant="primary" icon={Plus} onClick={() => openComposer('record')}>Yeni kayıt</Button>
        <div className="side-tools">
          <LiveState overview={overview} />
          <span className="spacer" />
          <ThemeToggle />
          <IconButton icon={Settings} label="Ayarlar" onClick={() => navigate('/sistem/ayarlar')} />
        </div>
      </div>
    </aside>
  );
}

function MobileBar({ path, overview }) {
  const review = overview?.counts?.review;
  return (
    <nav className="mobile-bar" aria-label="Ana gezinme">
      {AREAS.map((area) => (
        <Link key={area.key} to={area.path} aria-current={areaFor(path).key === area.key ? 'page' : undefined}>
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
  const { data: overview } = useQuery('v3/overview', '/api/v3/overview');
  setOwnerName(overview?.owner_name);
  const panel = parsePanel(location.search.get('panel'));

  useEffect(() => { connectLive(); }, []);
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
    const area = areaFor(location.path);
    document.title = `${area.label} · GabiOS`;
  }, [location.path]);

  return (
    <div className={`app ${panel ? 'with-inspector' : ''}`}>
      <a className="sr-only" href="#main">İçeriğe geç</a>
      <Sidebar path={location.path} overview={overview} />
      <main className="main" id="main">
        <div className="mobile-top">
          <Wordmark />
          <IconButton icon={Search} label="Ara" onClick={openPalette} />
          <IconButton icon={Plus} label="Yeni kayıt" onClick={() => openComposer('record')} />
          <ThemeToggle />
        </div>
        <div className="main-scroll"><ErrorBoundary resetKey={location.path}>{resolve(location.path)}</ErrorBoundary></div>
      </main>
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

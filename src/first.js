// Runs in the head of the page, before anything else is loaded: it puts on the colours of the last visit and already asks for
// everything the opened address shows. scripts/build.mjs writes it into dist/index.html.
import { screen, together } from './lib/data.js';

const root = document.documentElement;
let prefs = {};
try {
  prefs = JSON.parse(localStorage.getItem('gabios.prefs')) || {};
  if (prefs.theme && prefs.theme !== 'system') root.setAttribute('data-theme', prefs.theme);
  if (prefs.density) root.setAttribute('data-density', prefs.density);
  const day = JSON.parse(localStorage.getItem('gabios.day'));
  if (day) for (const [name, value] of [['--dh', day.h], ['--dc', day.c], ['--dl', day.l]]) root.style.setProperty(name, value);
} catch { /* storage is switched off: the page starts with its own colours */ }

const addresses = screen(decodeURI(location.pathname), new URLSearchParams(location.search), prefs.pinnedProjects?.length > 0);
window.firstAnswers = { addresses, request: fetch(together(addresses)) };

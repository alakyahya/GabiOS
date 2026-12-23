import React from 'react';
import { createRoot } from 'react-dom/client';
import './styles/tokens.css';
import './styles/base.css';
import './styles/components.css';
import './styles/shell.css';
import './styles/screens.css';
import { App } from './shell/App.jsx';
import { applyPrefs } from './shell/prefs.js';
import { adopt, connectLive, ready } from './lib/store.js';

applyPrefs();
const { addresses, request } = window.firstAnswers;
adopt(addresses, request);
connectLive();
// The first picture is the whole screen, not its skeleton; only an answer that takes long is filled in later.
await ready(addresses, 200);
createRoot(document.getElementById('root')).render(<App />);

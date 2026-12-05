import React from 'react';
import { createRoot } from 'react-dom/client';
import './styles/tokens.css';
import './styles/base.css';
import './styles/components.css';
import './styles/shell.css';
import './styles/screens.css';
import { App } from './shell/App.jsx';
import { applyPrefs } from './shell/prefs.js';

applyPrefs();
createRoot(document.getElementById('root')).render(<App />);

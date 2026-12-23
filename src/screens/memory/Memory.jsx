import React from 'react';
import { navigate } from '../../lib/router.js';
import { useQuery } from '../../lib/store.js';
import { at } from '../../lib/data.js';
import { Tabs } from '../../ui/index.jsx';
import { Inbox } from './Inbox.jsx';
import { Records } from './Records.jsx';
import Atlas from './Atlas.jsx';

export function Memory({ tab }) {
  const { data: overview } = useQuery(at.overview);
  const counts = overview?.counts || {};
  return (
    <div className={`page ${tab === 'atlas' ? 'full' : ''}`}>
      <header className="page-head">
        <div className="row"><h1>Hafıza</h1></div>
        <p>Ajanların her konuşmada okuduğu kalıcı kararlar, tercihler ve kurallar. Onaylı kayıtlar bağlama girer; incelemedekiler girmez.</p>
      </header>
      <Tabs value={tab} label="Hafıza bölümleri" onChange={(v) => navigate({ inbox: '/hafiza', records: '/hafiza/kayitlar', atlas: '/hafiza/atlas' }[v])} items={[
        { value: 'inbox', label: 'Gelen kutusu', count: counts.review },
        { value: 'records', label: 'Kayıtlar', count: counts.records },
        { value: 'atlas', label: 'Atlas' },
      ]} />
      {tab === 'inbox' && <Inbox />}
      {tab === 'records' && <Records />}
      {tab === 'atlas' && <Atlas />}
    </div>
  );
}

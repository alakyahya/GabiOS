import React, { Suspense, lazy } from 'react';
import { Plus } from 'lucide-react';
import { navigate } from '../../lib/router.js';
import { useQuery } from '../../lib/store.js';
import { Tabs, Button, Skeleton } from '../../ui/index.jsx';
import { openComposer } from '../../shell/ui-state.js';
import { Inbox } from './Inbox.jsx';
import { Records } from './Records.jsx';

const Atlas = lazy(() => import('./Atlas.jsx'));

export function Memory({ tab }) {
  const { data: overview } = useQuery('v3/overview', '/api/v3/overview');
  const counts = overview?.counts || {};
  return (
    <div className={`page ${tab === 'atlas' ? 'full' : ''}`}>
      <header className="page-head">
        <div className="row">
          <h1>Hafıza</h1>
          <div className="actions"><Button variant="primary" icon={Plus} onClick={() => openComposer('record')}>Yeni kayıt</Button></div>
        </div>
        <p>Ajanların her konuşmada okuduğu kalıcı kararlar, tercihler ve kurallar. Onaylı kayıtlar bağlama girer; incelemedekiler girmez.</p>
      </header>
      <Tabs value={tab} label="Hafıza bölümleri" onChange={(v) => navigate({ inbox: '/hafiza', records: '/hafiza/kayitlar', atlas: '/hafiza/atlas' }[v])} items={[
        { value: 'inbox', label: 'Gelen kutusu', count: counts.review },
        { value: 'records', label: 'Kayıtlar', count: counts.records },
        { value: 'atlas', label: 'Atlas' },
      ]} />
      {tab === 'inbox' && <Inbox />}
      {tab === 'records' && <Records />}
      {tab === 'atlas' && <Suspense fallback={<Skeleton rows={6} />}><Atlas /></Suspense>}
    </div>
  );
}

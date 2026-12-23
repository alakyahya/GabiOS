import React, { useState } from 'react';
import { ChevronLeft, ChevronRight, FileText } from 'lucide-react';
import { useQuery } from '../../lib/store.js';
import { at, filePart } from '../../lib/data.js';
import { FILE_STATUS } from '../../lib/labels.js';
import { Skeleton, Empty, Badge, IconButton } from '../../ui/index.jsx';

export function FilePanel({ file }) {
  const [path, part] = filePart(file);
  const [chunk, setChunk] = useState(part);
  const { data, error, loading } = useQuery(at.file(path, chunk));
  const name = path.split(/[\\/]/).pop();
  return (
    <div style={{ display: 'grid', gap: 14 }}>
      <div style={{ display: 'grid', gap: 6 }}>
        <h2 style={{ fontSize: 'var(--t-lg)', overflowWrap: 'anywhere' }}>{name}</h2>
        <span className="mono muted" style={{ overflowWrap: 'anywhere' }}>{path}</span>
      </div>
      {loading && <Skeleton rows={6} />}
      {error && <Empty icon={FileText} title="Metin gösterilemiyor">{error.message}</Empty>}
      {data && (
        <>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <Badge tone="outline">{FILE_STATUS[data.status] || data.status}</Badge>
            {data.chunks > 1 && (
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4, marginLeft: 'auto' }}>
                <IconButton icon={ChevronLeft} label="Önceki parça" disabled={chunk === 0} onClick={() => setChunk((c) => c - 1)} />
                <span className="mono muted">{chunk + 1}/{data.chunks}</span>
                <IconButton icon={ChevronRight} label="Sonraki parça" disabled={chunk >= data.chunks - 1} onClick={() => setChunk((c) => c + 1)} />
              </span>
            )}
          </div>
          <p className="muted" style={{ fontSize: 12 }}>{data.detail?.replace(' [catalog-v2]', '')}</p>
          <pre className="file-view">{data.text}</pre>
        </>
      )}
    </div>
  );
}

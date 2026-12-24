import { useMediaQuery } from '@mantine/hooks';
import { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { BindShell }      from '../components/BindShell';
import { ERROR_TEXT }     from '../components/formStyles';
import { SectionHeader }  from '../fujin/components/SectionHeader';
import { DataTable }      from '../fujin/components/DataTable';
import type { DataColumn }     from '../fujin/components/DataTable';
import type { Magnet, MagnetsData } from '../api/endpoints';
import { magnets as magnetsApi } from '../api/endpoints';
import { loadFailureMessage, useLatestRequest } from '../hooks/useLatestRequest';

const COLUMNS: DataColumn<Magnet>[] = [
  { key: 'title', label: 'Title', sortable: true },
  { key: 'date',  label: 'Date',  sortable: true, width: 110 },
  {
    key:    'hash',
    label:  'Hash',
    width:  100,
    render: (row) => (
      <span style={{ fontFamily: 'monospace', fontSize: 12, color: 'var(--fujin-text-muted)' }}>
        {row.hash.slice(0, 8)}…
      </span>
    ),
  },
];

const INPUT: React.CSSProperties = {
  fontFamily:  'inherit',
  fontSize:    13,
  color:       'var(--fujin-text-primary)',
  background:  'var(--fujin-bg-elevated)',
  border:      '1px solid var(--fujin-border-subtle)',
  padding:     '6px 10px',
  outline:     'none',
  flex:        1,
  maxWidth:    360,
};

const BTN_PRIMARY: React.CSSProperties = {
  fontFamily:  'inherit',
  fontSize:    12,
  fontWeight:  600,
  padding:     '6px 14px',
  border:      '1px solid var(--fujin-interactive-default)',
  background:  'var(--fujin-interactive-default)',
  color:       'var(--fujin-text-primary)',
  cursor:      'pointer',
};

const BTN_SECONDARY: React.CSSProperties = {
  fontFamily:  'inherit',
  fontSize:    12,
  padding:     '6px 14px',
  border:      '1px solid var(--fujin-border-subtle)',
  background:  'transparent',
  color:       'var(--fujin-text-secondary)',
  cursor:      'pointer',
};

const ERROR_PANEL: React.CSSProperties = {
  display:    'flex',
  alignItems: 'center',
  flexWrap:   'wrap',
  gap:        12,
  padding:    16,
  background: 'var(--fujin-bg-surface)',
  border:     '1px solid var(--fujin-status-danger)',
};

// Identifies one search: results and errors are kept with the search they
// answer, so the table never shows rows for a different search than the one
// in the address bar and the search box.
const searchKey = (q: string, p: number) => `${p}:${q}`;

export default function MagnetsPage() {
  // On a phone the hash column is dropped so the Download button stays in view.
  const isPhone = useMediaQuery('(max-width: 48em)');
  const [searchParams, setSearchParams] = useSearchParams();
  const query = searchParams.get('q') ?? '';
  const page  = Math.max(1, parseInt(searchParams.get('page') ?? '1', 10) || 1);
  const key   = searchKey(query, page);

  const [result,  setResult]  = useState<{ key: string; data: MagnetsData } | null>(null);
  const [failure, setFailure] = useState<{ key: string; message: string } | null>(null);
  const [loading, setLoading] = useState(true);
  const [attempt, setAttempt] = useState(0);
  const begin = useLatestRequest();

  // The search box follows the address, so Back, Forward and Clear show the
  // search whose results are listed.
  const [draft,    setDraft]    = useState(query);
  const [draftFor, setDraftFor] = useState(query);
  if (draftFor !== query) {
    setDraftFor(query);
    setDraft(query);
  }

  useEffect(() => {
    const isLatest = begin();
    const requested = searchKey(query, page);
    setLoading(true);
    setFailure(null);
    magnetsApi.list(query || undefined, page).then(
      (data) => {
        if (!isLatest()) return;
        setResult({ key: requested, data });
        setLoading(false);
      },
      (err: unknown) => {
        if (!isLatest()) return;
        const message = loadFailureMessage(err, 'the magnet list');
        if (message === null) return;
        setFailure({ key: requested, message });
        setLoading(false);
      },
    );
  }, [begin, query, page, attempt]);

  const retry = () => setAttempt((n) => n + 1);

  const handleSearch = (e: React.FormEvent) => {
    e.preventDefault();
    const q = draft.trim();
    // Searching again for what is already shown asks the server again.
    if (q === query && page === 1) {
      setDraft(q);
      retry();
      return;
    }
    setSearchParams(q ? { q } : {});
  };

  const setPage = (p: number) => {
    const params: Record<string, string> = { page: String(p) };
    if (query) params.q = query;
    setSearchParams(params);
  };

  const error = failure?.key === key ? failure.message : '';
  const data  = !error && result?.key === key ? result.data : null;

  return (
    <BindShell>
      <SectionHeader title="Magnets" description="Search and download indexed audiobook magnet links." />

      <form role="search" onSubmit={handleSearch} style={{ display: 'flex', gap: 8, marginTop: 20, marginBottom: 16 }}>
        <input
          type="text"
          aria-label="Search magnet titles"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          placeholder="Search by title…"
          style={INPUT}
        />
        <button type="submit" style={BTN_PRIMARY}>Search</button>
        {query && (
          <button type="button" style={BTN_SECONDARY} onClick={() => { setDraft(''); setSearchParams({}); }}>
            Clear
          </button>
        )}
      </form>

      {error ? (
        <div style={ERROR_PANEL}>
          <p role="alert" style={{ ...ERROR_TEXT, flex: 1, minWidth: 200 }}>{error}</p>
          <button type="button" style={BTN_SECONDARY} onClick={retry}>Retry</button>
        </div>
      ) : (
        <DataTable
          columns={isPhone ? COLUMNS.filter((c) => c.key !== 'hash') : COLUMNS}
          rows={data?.magnets ?? []}
          rowKey="hash"
          loading={loading || !data}
          emptyMessage={query ? `No results for “${query}”.` : 'No magnets indexed yet.'}
          rowActions={(row) => (
            <a
              href={row.magnet}
              style={{ fontSize: 11, padding: '3px 8px', border: '1px solid var(--fujin-border-subtle)', color: 'var(--fujin-text-secondary)', textDecoration: 'none' }}
            >
              Download
            </a>
          )}
        />
      )}

      {data && data.total_pages > 1 && (
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 12, fontSize: 12, color: 'var(--fujin-text-muted)' }}>
          <span>
            Page {data.page} of {data.total_pages} ({data.total_count.toLocaleString()} total)
          </span>
          <div style={{ display: 'flex', gap: 8 }}>
            <button
              style={{ ...BTN_SECONDARY, opacity: data.page <= 1 ? 0.4 : 1 }}
              disabled={data.page <= 1}
              onClick={() => setPage(data.page - 1)}
            >
              Previous
            </button>
            <button
              style={{ ...BTN_SECONDARY, opacity: data.page >= data.total_pages ? 0.4 : 1 }}
              disabled={data.page >= data.total_pages}
              onClick={() => setPage(data.page + 1)}
            >
              Next
            </button>
          </div>
        </div>
      )}
    </BindShell>
  );
}

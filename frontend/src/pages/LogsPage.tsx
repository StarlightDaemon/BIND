import { useEffect, useRef, useState } from 'react';
import { BindShell }    from '../components/BindShell';
import { BUTTON_SECONDARY, ERROR_TEXT } from '../components/formStyles';
import { SectionHeader } from '../fujin/components/SectionHeader';
import type { LogsData } from '../api/endpoints';
import { logs as logsApi } from '../api/endpoints';
import { loadFailureMessage, useLatestRequest } from '../hooks/useLatestRequest';

type LogType = 'security' | 'daemon';

const LOG_TYPES: LogType[] = ['security', 'daemon'];

const LOG_LABEL: Record<LogType, string> = {
  security: 'Security Log',
  daemon:   'Daemon Log',
};

const PANEL_ID = 'log-panel';
const tabId = (t: LogType) => `log-tab-${t}`;

const TAB: (active: boolean) => React.CSSProperties = (active) => ({
  fontFamily:      'inherit',
  fontSize:        12,
  fontWeight:      active ? 600 : 400,
  color:           active ? 'var(--fujin-text-primary)' : 'var(--fujin-text-muted)',
  padding:         '6px 16px',
  background:      active ? 'var(--fujin-bg-elevated)' : 'transparent',
  border:          '1px solid var(--fujin-border-subtle)',
  borderBottom:    active ? '1px solid var(--fujin-bg-elevated)' : '1px solid var(--fujin-border-subtle)',
  cursor:          'pointer',
  marginBottom:    -1,
  position:        'relative',
  zIndex:          active ? 1 : 0,
});

export default function LogsPage() {
  const [logType, setLogType] = useState<LogType>('security');
  // Lines and errors are kept with the log they belong to, so one tab never
  // shows another log's lines or file name.
  const [result,  setResult]  = useState<{ type: LogType; data: LogsData } | null>(null);
  const [failure, setFailure] = useState<{ type: LogType; message: string } | null>(null);
  const [loading, setLoading] = useState(true);
  const [attempt, setAttempt] = useState(0);
  const begin = useLatestRequest();
  const tabRefs = useRef<Partial<Record<LogType, HTMLButtonElement | null>>>({});

  useEffect(() => {
    const isLatest = begin();
    const requested = logType;
    setLoading(true);
    setFailure(null);
    logsApi.get(requested).then(
      (data) => {
        if (!isLatest()) return;
        setResult({ type: requested, data });
        setLoading(false);
      },
      (err: unknown) => {
        if (!isLatest()) return;
        const message = loadFailureMessage(err, `the ${LOG_LABEL[requested].toLowerCase()}`);
        if (message === null) return;
        setFailure({ type: requested, message });
        setLoading(false);
      },
    );
  }, [begin, logType, attempt]);

  const data    = result?.type === logType ? result.data : null;
  const error   = failure?.type === logType ? failure.message : '';
  const pending = !error && (loading || !data);

  // Arrow keys, Home and End move between the tabs (WAI-ARIA tabs pattern).
  const handleTabKey = (e: React.KeyboardEvent<HTMLButtonElement>) => {
    const index = LOG_TYPES.indexOf(logType);
    let next: number | null = null;
    if (e.key === 'ArrowRight') next = (index + 1) % LOG_TYPES.length;
    if (e.key === 'ArrowLeft')  next = (index - 1 + LOG_TYPES.length) % LOG_TYPES.length;
    if (e.key === 'Home')       next = 0;
    if (e.key === 'End')        next = LOG_TYPES.length - 1;
    if (next === null) return;
    e.preventDefault();
    const t = LOG_TYPES[next];
    setLogType(t);
    tabRefs.current[t]?.focus();
  };

  return (
    <BindShell>
      <SectionHeader
        title="System Logs"
        description="Monitor system activity, security events, and scraper history."
      />

      <div style={{ marginTop: 20 }}>
        <div role="tablist" aria-label="Log files" style={{ display: 'flex', gap: 0, marginBottom: 0 }}>
          {LOG_TYPES.map((t) => (
            <button
              key={t}
              ref={(el) => { tabRefs.current[t] = el; }}
              type="button"
              role="tab"
              id={tabId(t)}
              aria-selected={logType === t}
              aria-controls={PANEL_ID}
              tabIndex={logType === t ? 0 : -1}
              style={TAB(logType === t)}
              onClick={() => setLogType(t)}
              onKeyDown={handleTabKey}
            >
              {LOG_LABEL[t]}
            </button>
          ))}
        </div>

        <div
          role="tabpanel"
          id={PANEL_ID}
          aria-labelledby={tabId(logType)}
          aria-busy={pending}
          style={{
            background:  'var(--fujin-bg-surface)',
            border:      '1px solid var(--fujin-border-subtle)',
          }}
        >
          <div style={{
            display:        'flex',
            justifyContent: 'space-between',
            padding:        '8px 12px',
            borderBottom:   '1px solid var(--fujin-border-subtle)',
            fontSize:        11,
            color:          'var(--fujin-text-muted)',
          }}>
            <span>File: {data?.log_file ?? '—'}</span>
            {data && <span>Last {data.line_count} lines (Newest First)</span>}
          </div>

          <div
            style={{
              height:     540,
              overflowY:  'auto',
              fontFamily: 'monospace',
              fontSize:   12,
              lineHeight: 1.6,
              padding:    '8px 12px',
              color:      'var(--fujin-text-secondary)',
            }}
          >
            {error ? (
              <div style={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 12, fontFamily: 'inherit' }}>
                <p role="alert" style={{ ...ERROR_TEXT, flex: 1, minWidth: 200 }}>{error}</p>
                <button type="button" style={BUTTON_SECONDARY} onClick={() => setAttempt((n) => n + 1)}>
                  Retry
                </button>
              </div>
            ) : pending || !data ? (
              <span style={{ color: 'var(--fujin-text-muted)' }}>Loading…</span>
            ) : data.logs.length > 0 ? (
              data.logs.map((line, i) => (
                <div key={i} style={{ borderBottom: '1px solid var(--fujin-bg-elevated)', padding: '2px 0' }}>
                  {line || ' '}
                </div>
              ))
            ) : (
              <span style={{ color: 'var(--fujin-text-muted)' }}>No log entries found.</span>
            )}
          </div>
        </div>
      </div>
    </BindShell>
  );
}

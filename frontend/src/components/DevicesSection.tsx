import { useCallback, useEffect, useState } from 'react';
import { ApiError } from '../api/client';
import { sessions, type SessionsData } from '../api/endpoints';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../fujin/components/FujinToastProvider';
import { describeUserAgent } from '../userAgent';
import { ConfirmDialog } from './ConfirmDialog';
import {
  BUTTON_DANGER, BUTTON_SECONDARY, ERROR_TEXT, PANEL, SECTION_TITLE, TEXT, disabledStyle,
} from './formStyles';

// "5 minutes ago" for recent times, the full date and time otherwise.
function formatWhen(iso: string | null): string {
  if (!iso) return 'unknown';
  const when = new Date(iso);
  if (Number.isNaN(when.getTime())) return 'unknown';
  const minutes = Math.floor((Date.now() - when.getTime()) / 60_000);
  if (minutes < 1) return 'just now';
  if (minutes < 60) return `${minutes} minute${minutes === 1 ? '' : 's'} ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} hour${hours === 1 ? '' : 's'} ago`;
  return when.toLocaleString();
}

function fullTime(iso: string | null): string | undefined {
  if (!iso) return undefined;
  const when = new Date(iso);
  return Number.isNaN(when.getTime()) ? undefined : when.toLocaleString();
}

const ROW: React.CSSProperties = {
  display:        'flex',
  flexWrap:       'wrap',
  alignItems:     'center',
  justifyContent: 'space-between',
  gap:            12,
  padding:        '12px 0',
  borderTop:      '1px solid var(--fujin-border-subtle)',
};

const NAME: React.CSSProperties = {
  fontSize:   13,
  fontWeight: 600,
  color:      'var(--fujin-text-primary)',
  margin:     0,
};

const DETAIL: React.CSSProperties = {
  fontSize: 12,
  color:    'var(--fujin-text-muted)',
  margin:   '2px 0 0',
};

const THIS_DEVICE: React.CSSProperties = {
  marginLeft:    8,
  padding:       '1px 6px',
  fontSize:      10,
  fontWeight:    600,
  textTransform: 'uppercase',
  letterSpacing: '0.08em',
  color:         'var(--fujin-status-success)',
  border:        '1px solid var(--fujin-status-success)',
  whiteSpace:    'nowrap',
};

export function DevicesSection() {
  const { authEnabled, signedOut } = useAuth();
  const toast = useToast();
  const [data,       setData]       = useState<SessionsData | null>(null);
  const [error,      setError]      = useState('');
  const [busyId,     setBusyId]     = useState<string | null>(null);
  const [confirmAll, setConfirmAll] = useState(false);

  const load = useCallback(async () => {
    try {
      setData(await sessions.list());
      setError('');
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) return;
      setError('Could not load the list of signed-in devices.');
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  const failed = (err: unknown) => {
    if (err instanceof ApiError && err.status === 401) return;
    toast.show({ status: 'danger', message: err instanceof Error ? err.message : 'That did not work. Try again.' });
  };

  const revoke = async (id: string) => {
    setBusyId(id);
    try {
      const res = await sessions.revoke(id);
      if (res.current) {
        signedOut('This browser was signed out. Sign in again.');
        return;
      }
      toast.show({ status: 'success', message: res.message });
      await load();
    } catch (err) {
      failed(err);
    } finally {
      setBusyId(null);
    }
  };

  const forget = async (id: string) => {
    setBusyId(id);
    try {
      const res = await sessions.forget(id);
      toast.show({ status: 'success', message: res.message });
      await load();
    } catch (err) {
      failed(err);
    } finally {
      setBusyId(null);
    }
  };

  const revokeAll = async () => {
    try {
      await sessions.revokeAll();
      setConfirmAll(false);
      signedOut('You signed out everywhere, this browser included. Sign in again.');
    } catch (err) {
      setConfirmAll(false);
      failed(err);
    }
  };

  if (!authEnabled) {
    return (
      <div style={PANEL}>
        <p style={TEXT}>Sign-in is turned off, so there are no signed-in devices to show.</p>
      </div>
    );
  }

  return (
    <div>
      <section aria-labelledby="sessions-title">
        <h2 id="sessions-title" style={SECTION_TITLE}>Signed-in devices</h2>
        <div style={PANEL}>
          <p style={TEXT}>
            Every browser that is signed in now. A sign-in ends after 30 minutes without
            activity, and after 7 days at the latest.
          </p>
          {error && <p role="alert" style={{ ...ERROR_TEXT, marginTop: 12 }}>{error}</p>}
          {data && data.sessions.length === 0 && (
            <p style={{ ...TEXT, marginTop: 12 }}>No device is signed in.</p>
          )}
          {data && data.sessions.length > 0 && (
            <ul style={{ listStyle: 'none', padding: 0, margin: '12px 0 0' }}>
              {data.sessions.map((s) => (
                <li key={s.id} style={ROW}>
                  <div style={{ minWidth: 0, flex: '1 1 220px' }}>
                    <p style={NAME}>
                      {describeUserAgent(s.user_agent)}
                      {s.current && <span style={THIS_DEVICE}>This device</span>}
                    </p>
                    <p style={DETAIL}>
                      Last active <span title={fullTime(s.last_seen_at)}>{formatWhen(s.last_seen_at)}</span>
                      {s.ip ? ` from ${s.ip}` : ''}
                    </p>
                    <p style={DETAIL}>
                      Signed in <span title={fullTime(s.created_at)}>{formatWhen(s.created_at)}</span>
                    </p>
                  </div>
                  {!s.current && (
                    <button
                      type="button"
                      style={disabledStyle(BUTTON_SECONDARY, busyId === s.id)}
                      disabled={busyId === s.id}
                      onClick={() => { void revoke(s.id); }}
                      aria-label={`Sign out ${describeUserAgent(s.user_agent)}${s.ip ? ` at ${s.ip}` : ''}`}
                    >
                      Sign out
                    </button>
                  )}
                </li>
              ))}
            </ul>
          )}
          <div style={{ borderTop: '1px solid var(--fujin-border-subtle)', paddingTop: 12, display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
            <p style={{ ...TEXT, flex: '1 1 220px' }}>
              Lost a phone or used a shared computer? Sign out everywhere, then change your password.
            </p>
            <button type="button" style={BUTTON_DANGER} onClick={() => setConfirmAll(true)}>
              Sign out everywhere
            </button>
          </div>
        </div>
      </section>

      <section aria-labelledby="remembered-title" style={{ marginTop: 32 }}>
        <h2 id="remembered-title" style={SECTION_TITLE}>Remembered browsers</h2>
        <div style={PANEL}>
          <p style={TEXT}>
            A browser that signed in here before is remembered for 90 days: it can still try to
            sign in while wrong passwords from other addresses have locked sign-in for everyone else, but it never
            skips the password or the code. Browsers that are signed in now are listed above.
          </p>
          {data && data.remembered.length === 0 && (
            <p style={{ ...TEXT, marginTop: 12 }}>No other browser is remembered.</p>
          )}
          {data && data.remembered.length > 0 && (
            <ul style={{ listStyle: 'none', padding: 0, margin: '12px 0 0' }}>
              {data.remembered.map((d) => (
                <li key={d.id} style={ROW}>
                  <div style={{ minWidth: 0, flex: '1 1 220px' }}>
                    <p style={NAME}>{describeUserAgent(d.user_agent)}</p>
                    <p style={DETAIL}>
                      Last signed in <span title={fullTime(d.last_used_at)}>{formatWhen(d.last_used_at)}</span>
                      {d.ip ? ` from ${d.ip}` : ''}
                    </p>
                  </div>
                  <button
                    type="button"
                    style={disabledStyle(BUTTON_SECONDARY, busyId === d.id)}
                    disabled={busyId === d.id}
                    onClick={() => { void forget(d.id); }}
                    aria-label={`Forget ${describeUserAgent(d.user_agent)}${d.ip ? ` at ${d.ip}` : ''}`}
                  >
                    Forget
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>

      <ConfirmDialog
        opened={confirmAll}
        title="Sign out everywhere?"
        confirmLabel="Sign out everywhere"
        onCancel={() => setConfirmAll(false)}
        onConfirm={revokeAll}
      >
        Every device is signed out, this one included, and every remembered browser is
        forgotten. You will need to sign in again here.
      </ConfirmDialog>
    </div>
  );
}

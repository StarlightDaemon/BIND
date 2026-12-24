import { type FormEvent, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { FormShell }  from '../fujin/components/FormShell';
import { SessionCheckError, useAuth } from '../context/AuthContext';
import { ApiError }   from '../api/client';

const OUTER: React.CSSProperties = {
  minHeight:      '100vh',
  display:        'flex',
  alignItems:     'center',
  justifyContent: 'center',
  background:     'var(--fujin-bg-base)',
  padding:        '0 16px',
  boxSizing:      'border-box',
};

const CARD: React.CSSProperties = {
  width:    '100%',
  maxWidth: 340,
};

const HEADER: React.CSSProperties = {
  padding:      '20px 0 16px',
  borderBottom: '1px solid var(--fujin-border-subtle)',
  marginBottom: 0,
  textAlign:    'center',
};

const WORDMARK: React.CSSProperties = {
  fontFamily:    'monospace',
  fontSize:      20,
  fontWeight:    700,
  letterSpacing: 4,
  color:         'var(--fujin-text-primary)',
  margin:        0,
};

const SUBTITLE: React.CSSProperties = {
  fontFamily: 'inherit',
  fontSize:   12,
  color:      'var(--fujin-text-muted)',
  margin:     '6px 0 0',
};

const LABEL: React.CSSProperties = {
  display:      'block',
  fontSize:     12,
  fontWeight:   600,
  color:        'var(--fujin-text-secondary)',
  marginBottom: 4,
};

const INPUT: React.CSSProperties = {
  display:    'block',
  width:      '100%',
  fontFamily: 'inherit',
  fontSize:   13,
  color:      'var(--fujin-text-primary)',
  background: 'var(--fujin-bg-elevated)',
  border:     '1px solid var(--fujin-border-subtle)',
  padding:    '6px 10px',
  outline:    'none',
  boxSizing:  'border-box',
};

const HELPER: React.CSSProperties = {
  display:   'block',
  marginTop: 4,
  fontSize:  11,
  color:     'var(--fujin-text-muted)',
};

const STEP_TEXT: React.CSSProperties = {
  margin:     0,
  fontSize:   12,
  color:      'var(--fujin-text-secondary)',
  lineHeight: 1.5,
};

const LINK_BUTTON: React.CSSProperties = {
  background:     'transparent',
  border:         'none',
  padding:        0,
  fontFamily:     'inherit',
  fontSize:       12,
  color:          'var(--fujin-text-secondary)',
  textDecoration: 'underline',
  cursor:         'pointer',
};

function noticeStyle(color: string): React.CSSProperties {
  return {
    padding:      '8px 12px',
    margin:       '12px 0',
    fontSize:     12,
    color,
    background:   'var(--fujin-bg-elevated)',
    border:       `1px solid ${color}`,
    borderRadius: 2,
    textAlign:    'center',
  };
}

// Shown with a refused code. The server refuses a code that was already
// used (each one works once) with the same words as a wrong one.
const REUSED_CODE_HINT =
  'Each code works only once. If you already entered this code, wait for your app to show a new one.';

export default function LoginPage() {
  const { login, loginCode, refresh, notice: authNotice, noticeTone } = useAuth();
  const navigate   = useNavigate();
  const [fields,     setFields]     = useState({ username: '', password: '' });
  // "confirm": the server accepted the sign-in, but the check of the new
  // session that follows did not get through.
  const [step,       setStep]       = useState<'password' | 'code' | 'confirm'>('password');
  const [code,       setCode]       = useState('');
  const [useBackup,  setUseBackup]  = useState(false);
  const [error,      setError]      = useState('');
  const [codeHint,   setCodeHint]   = useState('');
  const [loading,    setLoading]    = useState(false);

  const failed = (err: unknown) =>
    err instanceof ApiError ? err.message : 'Could not reach BIND. Check the connection and try again.';

  const startAgain = (message = '') => {
    setStep('password');
    setCode('');
    setCodeHint('');
    setError(message);
  };

  // Handles a sign-in the server accepted but this page could not confirm.
  // Returns false for any other error.
  const unconfirmed = (err: unknown): boolean => {
    if (!(err instanceof SessionCheckError)) return false;
    setFields((p) => ({ ...p, password: '' }));
    setCode('');
    if (err.result === 'unreachable') {
      setError('');
      setStep('confirm');
    } else {
      startAgain(err.message);
    }
    return true;
  };

  const handlePassword = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    if (!fields.username || !fields.password) {
      setError('Enter your user name and password.');
      return;
    }
    setLoading(true);
    try {
      const needsCode = await login(fields.username, fields.password);
      if (needsCode) {
        setFields((p) => ({ ...p, password: '' }));
        setCode('');
        setCodeHint('');
        setUseBackup(false);
        setStep('code');
      } else {
        navigate('/');
      }
    } catch (err) {
      if (!unconfirmed(err)) setError(failed(err));
    } finally {
      setLoading(false);
    }
  };

  // Checks the session again without sending the password or code again.
  const retryConfirm = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    setLoading(true);
    try {
      const result = await refresh();
      if (result === 'signed-in') {
        navigate('/');
      } else if (result === 'signed-out') {
        startAgain('BIND did not keep the sign-in. Sign in again.');
      } else {
        setError('BIND still did not answer. Check the connection and try again.');
      }
    } finally {
      setLoading(false);
    }
  };

  const handleCode = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    const entered = code.trim();
    if (!entered) {
      setError(useBackup ? 'Enter one of your backup codes.' : 'Enter the 6-digit code from your authenticator app.');
      return;
    }
    setCodeHint('');
    setLoading(true);
    try {
      await loginCode(useBackup ? entered : entered.replace(/\s+/g, ''));
      navigate('/');
    } catch (err) {
      if (unconfirmed(err)) return;
      if (err instanceof ApiError && err.body.reason === 'pending_expired') {
        startAgain(err.message);
      } else {
        setError(failed(err));
        // A refusal of the code itself (not a lockout or a lost connection).
        if (err instanceof ApiError && err.status === 401) {
          setCodeHint(useBackup ? 'Each backup code works only once. Use one you have not used yet.' : REUSED_CODE_HINT);
        }
        setCode('');
      }
    } finally {
      setLoading(false);
    }
  };

  const set = (k: keyof typeof fields) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setFields((p) => ({ ...p, [k]: e.target.value }));

  // Shown only on the password step: why this browser was signed out, or
  // that the account was just created.
  const notice = step === 'password' ? authNotice : '';

  return (
    <div style={OUTER}>
      <main style={CARD}>
        <div style={HEADER}>
          <h1 style={WORDMARK}>BIND</h1>
          <p style={SUBTITLE}>Book Indexing Network Daemon</p>
        </div>
        {notice && (
          <div
            role="status"
            style={noticeStyle(noticeTone === 'warning' ? 'var(--fujin-status-warning)' : 'var(--fujin-status-success)')}
          >
            {notice}
          </div>
        )}

        {step === 'confirm' ? (
          <FormShell onSubmit={retryConfirm} submitLabel="Try again" loading={loading} error={error}>
            <p role="status" style={STEP_TEXT}>
              BIND accepted your sign-in, but this page could not confirm it because BIND did
              not answer. Check the connection, then try again. You do not need to enter your
              password again.
            </p>
          </FormShell>
        ) : step === 'password' ? (
          <FormShell onSubmit={handlePassword} submitLabel="Sign In" loading={loading} error={error}>
            <div>
              <label style={LABEL} htmlFor="login-username">User name</label>
              <input
                id="login-username"
                type="text"
                style={INPUT}
                value={fields.username}
                onChange={set('username')}
                autoComplete="username"
                autoCapitalize="none"
                spellCheck={false}
                required
              />
            </div>
            <div>
              <label style={LABEL} htmlFor="login-password">Password</label>
              <input
                id="login-password"
                type="password"
                style={INPUT}
                value={fields.password}
                onChange={set('password')}
                autoComplete="current-password"
                required
              />
            </div>
          </FormShell>
        ) : (
          <FormShell
            onSubmit={handleCode}
            submitLabel="Sign In"
            loading={loading}
            error={error}
            actions={(
              <button type="button" style={LINK_BUTTON} onClick={() => startAgain()}>
                Start again
              </button>
            )}
          >
            <p style={STEP_TEXT}>
              {useBackup
                ? 'Enter one of the backup codes you saved when you turned on two-step sign-in.'
                : 'Your password was right. Now enter the 6-digit code from your authenticator app.'}
            </p>
            <div>
              <label style={LABEL} htmlFor="login-code">{useBackup ? 'Backup code' : 'Code'}</label>
              {useBackup ? (
                <input
                  key="backup"
                  id="login-code"
                  type="text"
                  style={{ ...INPUT, fontFamily: 'monospace' }}
                  value={code}
                  onChange={(e) => setCode(e.target.value)}
                  autoComplete="off"
                  autoCapitalize="none"
                  spellCheck={false}
                  placeholder="xxxxx-xxxxx"
                  maxLength={32}
                  aria-describedby={codeHint ? 'login-code-hint' : undefined}
                  autoFocus
                  required
                />
              ) : (
                <input
                  key="totp"
                  id="login-code"
                  type="text"
                  style={{ ...INPUT, fontFamily: 'monospace', letterSpacing: 2 }}
                  value={code}
                  onChange={(e) => setCode(e.target.value)}
                  autoComplete="one-time-code"
                  inputMode="numeric"
                  maxLength={8}
                  aria-describedby={codeHint ? 'login-code-hint' : undefined}
                  autoFocus
                  required
                />
              )}
              {useBackup && !codeHint && <span style={HELPER}>Each backup code works only once.</span>}
              {codeHint && <span id="login-code-hint" style={HELPER}>{codeHint}</span>}
            </div>
            <div>
              <button
                type="button"
                style={LINK_BUTTON}
                onClick={() => { setUseBackup((b) => !b); setCode(''); setError(''); setCodeHint(''); }}
              >
                {useBackup ? 'Use the code from your app instead' : 'Use a backup code instead'}
              </button>
            </div>
          </FormShell>
        )}
      </main>
    </div>
  );
}

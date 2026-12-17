import { type FormEvent, useState } from 'react';
import { useNavigate, useLocation } from 'react-router-dom';
import { FormShell }  from '../fujin/components/FormShell';
import { useAuth }    from '../context/AuthContext';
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

export default function LoginPage() {
  const { login, loginCode, notice: signedOutNotice } = useAuth();
  const navigate   = useNavigate();
  const location   = useLocation();
  const createdNotice = (location.state as { notice?: string } | null)?.notice ?? '';
  const [fields,     setFields]     = useState({ username: '', password: '' });
  const [step,       setStep]       = useState<'password' | 'code'>('password');
  const [code,       setCode]       = useState('');
  const [useBackup,  setUseBackup]  = useState(false);
  const [error,      setError]      = useState('');
  const [loading,    setLoading]    = useState(false);

  const failed = (err: unknown) =>
    err instanceof ApiError ? err.message : 'Could not reach BIND. Check the connection and try again.';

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
        setUseBackup(false);
        setStep('code');
      } else {
        navigate('/');
      }
    } catch (err) {
      setError(failed(err));
    } finally {
      setLoading(false);
    }
  };

  const startAgain = (message = '') => {
    setStep('password');
    setCode('');
    setError(message);
  };

  const handleCode = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    const entered = code.trim();
    if (!entered) {
      setError(useBackup ? 'Enter one of your backup codes.' : 'Enter the 6-digit code from your authenticator app.');
      return;
    }
    setLoading(true);
    try {
      await loginCode(useBackup ? entered : entered.replace(/\s+/g, ''));
      navigate('/');
    } catch (err) {
      if (err instanceof ApiError && err.body.reason === 'pending_expired') {
        startAgain(err.message);
      } else {
        setError(failed(err));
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
  const notice = step === 'password' ? (signedOutNotice || createdNotice) : '';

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
            style={noticeStyle(signedOutNotice ? 'var(--fujin-status-warning)' : 'var(--fujin-status-success)')}
          >
            {notice}
          </div>
        )}

        {step === 'password' ? (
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
                  autoFocus
                  required
                />
              )}
              {useBackup && <span style={HELPER}>Each backup code works only once.</span>}
            </div>
            <div>
              <button
                type="button"
                style={LINK_BUTTON}
                onClick={() => { setUseBackup((b) => !b); setCode(''); setError(''); }}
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

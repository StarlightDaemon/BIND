import { type FormEvent, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { FormShell } from '../fujin/components/FormShell';
import { setup }     from '../api/endpoints';
import { ApiError }  from '../api/client';
import { useAuth }   from '../context/AuthContext';
import { PASSWORD_HINT, PASSWORD_MAX_LENGTH, PASSWORD_MIN_LENGTH, checkNewPassword } from '../passwordRules';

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
  maxWidth: 360,
  padding: 0,
};

const HEADER: React.CSSProperties = {
  textAlign:    'center',
  padding:      '24px 24px 16px',
  background:   'var(--fujin-bg-surface)',
  border:       '1px solid var(--fujin-border-subtle)',
  borderBottom: 'none',
};

const TITLE: React.CSSProperties = {
  fontFamily:    'inherit',
  fontSize:      18,
  fontWeight:    700,
  color:         'var(--fujin-text-primary)',
  margin:        '12px 0 4px',
};

const SUBTITLE: React.CSSProperties = {
  fontFamily: 'inherit',
  fontSize:   12,
  color:      'var(--fujin-text-muted)',
  margin:     0,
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

// BIND calendar/event SVG (retained from original setup.html)
function BindIcon() {
  return (
    <svg width="48" height="48" viewBox="0 0 32 32" xmlns="http://www.w3.org/2000/svg" fill="currentColor" style={{ color: 'var(--fujin-interactive-default)' }}>
      <path d="M26,30H6a2.0023,2.0023,0,0,1-2-2V12a2.0023,2.0023,0,0,1,2-2H26a2.0023,2.0023,0,0,1,2,2V28A2.0023,2.0023,0,0,1,26,30ZM6,12V28H26V12Z"/>
      <path d="M10,8H22a2.0023,2.0023,0,0,0,2-2V4a2.0023,2.0023,0,0,0-2-2H10A2.0023,2.0023,0,0,0,8,4V6A2.0023,2.0023,0,0,0,10,8ZM10,4H22V6H10Z"/>
      <path d="M16,16a3,3,0,1,0,3,3A3.0033,3.0033,0,0,0,16,16Zm0,4a1,1,0,1,1,1-1A1.0009,1.0009,0,0,1,16,20Z"/>
      <path d="M22,24H10v-2h.8535A4.9818,4.9818,0,0,1,16,23a4.9818,4.9818,0,0,1,5.1465-1H22Z"/>
    </svg>
  );
}

// The way back in when the password is lost (see docs/TROUBLESHOOTING.md).
const RESET_COMMAND = 'python -m src.admin reset-password';

const EMPTY = { code: '', username: '', password: '', confirm: '' };

interface SetupPageProps {
  onSetupComplete?: () => void;
}

export default function SetupPage({ onSetupComplete }: SetupPageProps) {
  const navigate = useNavigate();
  const { showNotice } = useAuth();
  const [fields,   setFields]  = useState(EMPTY);
  const [error,    setError]   = useState('');
  const [loading,  setLoading] = useState(false);

  const finish = (notice: string, tone: 'success' | 'warning' = 'success') => {
    setFields(EMPTY);
    showNotice(notice, tone);
    onSetupComplete?.();
    navigate('/login');
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    const problem = checkNewPassword(fields.password, fields.username);
    if (problem) {
      setError(problem);
      return;
    }
    if (fields.password !== fields.confirm) {
      setError('Passwords do not match.');
      return;
    }
    setLoading(true);
    try {
      const { message } = await setup.create(fields.code, fields.username, fields.password, fields.confirm);
      const created = 'Account created. Sign in with your new account.';
      finish(message ? `${created} ${message}` : created, message ? 'warning' : 'success');
    } catch (err) {
      // The account may exist although this page did not hear so: the
      // reply was lost, or an earlier try went through. Ask before saying
      // that setup failed.
      let complete = false;
      try {
        complete = (await setup.status()).setup_complete;
      } catch {
        // Nothing more is known; report the original error.
      }
      if (complete) {
        finish(
          'An account already exists, so setup is finished. If you just created it, sign in with it. '
          + `If you did not, reset the password from the container: ${RESET_COMMAND}.`,
        );
        return;
      }
      setError(err instanceof ApiError
        ? err.message
        : 'Could not reach BIND, so the account was not confirmed. Check the connection and try again.');
    } finally {
      setLoading(false);
    }
  };

  const set = (k: keyof typeof fields) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setFields((p) => ({ ...p, [k]: e.target.value }));

  return (
    <div style={OUTER}>
      <div style={CARD}>
        <div style={HEADER}>
          <BindIcon />
          <h1 style={TITLE}>Welcome to BIND</h1>
          <p style={SUBTITLE}>Create your admin account to get started</p>
        </div>
        <FormShell onSubmit={handleSubmit} submitLabel="Create Account" loading={loading} error={error}>
          <div>
            <label style={LABEL} htmlFor="setup-code">Setup code</label>
            <input
              id="setup-code"
              type="text"
              style={INPUT}
              value={fields.code}
              onChange={set('code')}
              required
              maxLength={64}
              placeholder="XXXX-XXXX-XXXX"
              aria-describedby="setup-code-help"
              autoComplete="off"
              autoCapitalize="characters"
              spellCheck={false}
            />
            <span id="setup-code-help" style={HELPER}>
              BIND prints this code in its container log. Open the log in your platform&apos;s container
              or app page, or run <code>docker logs bind</code>. Every start prints a new code; use the newest.
            </span>
          </div>
          <div>
            <label style={LABEL} htmlFor="setup-username">Username</label>
            <input
              id="setup-username"
              type="text"
              style={INPUT}
              value={fields.username}
              onChange={set('username')}
              required
              pattern="[a-zA-Z0-9_]{3,32}"
              aria-describedby="setup-username-help"
              autoComplete="username"
            />
            <span id="setup-username-help" style={HELPER}>3–32 characters, letters, numbers, or underscore</span>
          </div>
          <div>
            <label style={LABEL} htmlFor="setup-password">Password</label>
            <input
              id="setup-password"
              type="password"
              style={INPUT}
              value={fields.password}
              onChange={set('password')}
              aria-describedby="setup-password-help"
              required
              minLength={PASSWORD_MIN_LENGTH}
              maxLength={PASSWORD_MAX_LENGTH}
              autoComplete="new-password"
            />
            <span id="setup-password-help" style={HELPER}>{PASSWORD_HINT}</span>
          </div>
          <div>
            <label style={LABEL} htmlFor="setup-confirm">Confirm Password</label>
            <input
              id="setup-confirm"
              type="password"
              style={INPUT}
              value={fields.confirm}
              onChange={set('confirm')}
              required
              minLength={PASSWORD_MIN_LENGTH}
              maxLength={PASSWORD_MAX_LENGTH}
              autoComplete="new-password"
            />
          </div>
        </FormShell>
        <p style={{ ...HELPER, textAlign: 'center', margin: '12px 0 0', lineHeight: 1.5 }}>
          Already used BIND before? Your archive is kept, but nothing is collected until an account
          exists. The container log says what to check first.
        </p>
        <p style={{ ...HELPER, textAlign: 'center', margin: '12px 0 0', lineHeight: 1.5 }}>
          This is the only account. Keep the password somewhere safe: if it is lost, reset it
          from the container with <code>{RESET_COMMAND}</code>.
        </p>
      </div>
    </div>
  );
}

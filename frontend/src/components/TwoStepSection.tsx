import { type FormEvent, useCallback, useEffect, useState } from 'react';
import { ApiError } from '../api/client';
import { twoFactor, type TwoFactorSetup, type TwoFactorStatus } from '../api/endpoints';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../fujin/components/FujinToastProvider';
import { BackupCodes } from './BackupCodes';
import { QrCode } from './QrCode';
import { ReauthDialog, type ReauthInput } from './ReauthDialog';
import {
  BUTTON_DANGER, BUTTON_PRIMARY, BUTTON_ROW, BUTTON_SECONDARY, CODE_INPUT, ERROR_TEXT, HELPER, LABEL,
  PANEL, SECTION, SECTION_TITLE, TEXT, disabledStyle,
} from './formStyles';

type Dialog = 'setup' | 'disable' | 'new-codes' | null;

// "ABCD EFGH ..." is easier to type by hand than one long string.
function groupSecret(secret: string): string {
  return secret.replace(/(.{4})/g, '$1 ').trim();
}

export function TwoStepSection() {
  const { refresh } = useAuth();
  const toast = useToast();
  const [status,      setStatus]      = useState<TwoFactorStatus | null>(null);
  const [loadError,   setLoadError]   = useState('');
  const [dialog,      setDialog]      = useState<Dialog>(null);
  const [setup,       setSetup]       = useState<TwoFactorSetup | null>(null);
  const [code,        setCode]        = useState('');
  const [codeError,   setCodeError]   = useState('');
  const [confirming,  setConfirming]  = useState(false);
  const [backupCodes, setBackupCodes] = useState<string[] | null>(null);

  const load = useCallback(async () => {
    try {
      setStatus(await twoFactor.status());
      setLoadError('');
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) return;
      setLoadError('Could not load the two-step sign-in status.');
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  const startSetup = async ({ password }: ReauthInput) => {
    const started = await twoFactor.setup(password);
    setSetup(started);
    setCode('');
    setCodeError('');
    setDialog(null);
  };

  const confirmSetup = async (e: FormEvent) => {
    e.preventDefault();
    const entered = code.replace(/\s+/g, '');
    if (!entered) {
      setCodeError('Enter the 6-digit code your authenticator app shows for BIND.');
      return;
    }
    setConfirming(true);
    setCodeError('');
    try {
      const res = await twoFactor.enable(entered);
      setSetup(null);
      setBackupCodes(res.backup_codes);
      toast.show({ status: 'success', message: res.message });
      await Promise.all([load(), refresh()]);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) return;
      setCodeError(err instanceof Error ? err.message : 'Could not turn on two-step sign-in.');
      setCode('');
    } finally {
      setConfirming(false);
    }
  };

  const disable = async ({ password, code: entered }: ReauthInput) => {
    const res = await twoFactor.disable(password, entered);
    setDialog(null);
    setBackupCodes(null);
    toast.show({ status: 'success', message: res.message });
    await Promise.all([load(), refresh()]);
  };

  const newCodes = async ({ password, code: entered }: ReauthInput) => {
    const res = await twoFactor.newBackupCodes(password, entered);
    setDialog(null);
    setBackupCodes(res.backup_codes);
    toast.show({ status: 'success', message: res.message });
    await load();
  };

  const enabled = status?.enabled ?? false;

  return (
    <section style={SECTION} aria-labelledby="two-step-title">
      <h2 id="two-step-title" style={SECTION_TITLE}>Two-step sign-in</h2>
      <div style={PANEL}>
        <p style={TEXT}>
          With two-step sign-in, signing in needs your password and a 6-digit code from an
          authenticator app on your phone (for example Aegis, 2FAS, Google Authenticator or
          Microsoft Authenticator). Someone who learns your password still cannot sign in.
        </p>

        {loadError && <p role="alert" style={{ ...ERROR_TEXT, marginTop: 12 }}>{loadError}</p>}

        {status && !setup && !backupCodes && (
          <>
            <p style={{ ...TEXT, marginTop: 12, fontWeight: 600, color: 'var(--fujin-text-primary)' }}>
              {enabled
                ? `Two-step sign-in is on. ${status.backup_codes_left} of 10 backup codes left.`
                : 'Two-step sign-in is off.'}
            </p>
            {enabled && status.backup_codes_left <= 3 && (
              <p style={{ ...TEXT, color: 'var(--fujin-status-warning)', marginTop: 4 }}>
                Few backup codes are left. Get new ones so you are not locked out if you lose your phone.
              </p>
            )}
            <div style={{ ...BUTTON_ROW, justifyContent: 'flex-start' }}>
              {enabled ? (
                <>
                  <button type="button" style={BUTTON_SECONDARY} onClick={() => setDialog('new-codes')}>
                    Get new backup codes
                  </button>
                  <button type="button" style={BUTTON_DANGER} onClick={() => setDialog('disable')}>
                    Turn off two-step sign-in
                  </button>
                </>
              ) : (
                <button type="button" style={BUTTON_PRIMARY} onClick={() => setDialog('setup')}>
                  Set up two-step sign-in
                </button>
              )}
            </div>
          </>
        )}

        {setup && (
          <form onSubmit={confirmSetup} noValidate style={{ marginTop: 16 }} aria-label="Set up two-step sign-in">
            <p style={{ ...TEXT, fontWeight: 600, color: 'var(--fujin-text-primary)' }}>
              1. Scan this QR code with your authenticator app.
            </p>
            <div style={{ margin: '12px 0', padding: 8, background: '#ffffff', display: 'inline-block' }}>
              <QrCode value={setup.otpauth_uri} label="QR code for adding BIND to an authenticator app" />
            </div>
            <p style={TEXT}>
              Cannot scan it? Choose to enter a key by hand in the app and type this key
              (time-based, 6 digits):
            </p>
            <p
              style={{
                fontFamily: 'monospace', fontSize: 14, margin: '6px 0 0', wordBreak: 'break-all',
                color: 'var(--fujin-text-primary)', userSelect: 'all',
              }}
              aria-label="Key for entering by hand"
            >
              {groupSecret(setup.secret)}
            </p>
            <p style={{ ...TEXT, fontWeight: 600, color: 'var(--fujin-text-primary)', marginTop: 16 }}>
              2. Enter the code the app now shows for BIND.
            </p>
            <div style={{ marginTop: 8, maxWidth: 220 }}>
              <label style={LABEL} htmlFor="totp-setup-code">Code</label>
              <input
                id="totp-setup-code"
                type="text"
                style={CODE_INPUT}
                value={code}
                onChange={(e) => setCode(e.target.value)}
                autoComplete="one-time-code"
                inputMode="numeric"
                maxLength={8}
                autoFocus
                required
              />
              <span style={HELPER}>This set-up is valid for 15 minutes.</span>
            </div>
            {codeError && <p role="alert" style={{ ...ERROR_TEXT, marginTop: 8 }}>{codeError}</p>}
            <p style={{ ...TEXT, marginTop: 12 }}>
              Turning it on signs out every other device. This browser stays signed in.
            </p>
            <div style={{ ...BUTTON_ROW, justifyContent: 'flex-start' }}>
              <button type="button" style={BUTTON_SECONDARY} onClick={() => setSetup(null)}>Cancel</button>
              <button type="submit" disabled={confirming} style={disabledStyle(BUTTON_PRIMARY, confirming)}>
                {confirming ? 'Checking…' : 'Turn on two-step sign-in'}
              </button>
            </div>
          </form>
        )}

        {backupCodes && (
          <div style={{ marginTop: 16 }}>
            <BackupCodes codes={backupCodes} onDone={() => setBackupCodes(null)} />
          </div>
        )}
      </div>

      <ReauthDialog
        opened={dialog === 'setup'}
        title="Set up two-step sign-in"
        codeRequired={false}
        confirmLabel="Continue"
        onCancel={() => setDialog(null)}
        onConfirm={startSetup}
      >
        Enter your password to start. You will need your authenticator app next.
      </ReauthDialog>
      <ReauthDialog
        opened={dialog === 'disable'}
        title="Turn off two-step sign-in"
        codeRequired
        confirmLabel="Turn off"
        danger
        onCancel={() => setDialog(null)}
        onConfirm={disable}
      >
        Signing in will need only your password again. Your backup codes stop working.
      </ReauthDialog>
      <ReauthDialog
        opened={dialog === 'new-codes'}
        title="Get new backup codes"
        codeRequired
        confirmLabel="Get new codes"
        onCancel={() => setDialog(null)}
        onConfirm={newCodes}
      >
        You get ten new backup codes. The old ones stop working.
      </ReauthDialog>
    </section>
  );
}

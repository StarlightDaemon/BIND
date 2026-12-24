import { type FormEvent, type ReactNode, useEffect, useState } from 'react';
import { Modal } from '@mantine/core';
import { ApiError } from '../api/client';
import {
  BUTTON_PRIMARY, BUTTON_ROW, BUTTON_SECONDARY, CODE_INPUT, ERROR_TEXT, HELPER, INPUT, LABEL, TEXT,
  disabledStyle,
} from './formStyles';

export interface ReauthInput {
  password: string;
  code:     string;
}

interface ReauthDialogProps {
  opened:        boolean;
  title:         string;
  children?:     ReactNode;      // what the change does, in a sentence or two
  // Ask for a code from the authenticator app (or a backup code) too.
  codeRequired:  boolean;
  confirmLabel:  string;
  danger?:       boolean;
  onCancel:      () => void;
  // Does the change. Throws ApiError with the server's message when the
  // password or code is wrong; the dialog shows it and stays open.
  onConfirm:     (input: ReauthInput) => Promise<void>;
}

// Asks for the account password (and a code, with two-step sign-in on)
// before a change that weakens protection or changes the sign-in itself.
export function ReauthDialog({
  opened, title, children, codeRequired, confirmLabel, danger, onCancel, onConfirm,
}: ReauthDialogProps) {
  const [password, setPassword] = useState('');
  const [code,     setCode]     = useState('');
  const [error,    setError]    = useState('');
  const [busy,     setBusy]     = useState(false);
  // The server may say a code is needed after all (for example when
  // two-step sign-in was turned on in another browser).
  const [askCode,  setAskCode]  = useState(codeRequired);

  useEffect(() => {
    if (opened) {
      setPassword('');
      setCode('');
      setError('');
      setBusy(false);
      setAskCode(codeRequired);
    }
  }, [opened, codeRequired]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    if (!password) {
      setError('Enter your password.');
      return;
    }
    if (askCode && !code.trim()) {
      setError('Enter the code from your authenticator app, or a backup code.');
      return;
    }
    setError('');
    setBusy(true);
    try {
      await onConfirm({ password, code: code.trim() });
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.body.totp_required) setAskCode(true);
        setError(err.message);
      } else {
        setError('Could not reach BIND. Check the connection and try again.');
      }
      setPassword('');
      setCode('');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal opened={opened} onClose={onCancel} title={title} centered size="sm" withinPortal={false}>
      <form onSubmit={submit} noValidate>
        {children && <div style={{ ...TEXT, marginBottom: 12 }}>{children}</div>}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <div>
            <label style={LABEL} htmlFor="reauth-password">Your password</label>
            <input
              id="reauth-password"
              type="password"
              style={INPUT}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="current-password"
              data-autofocus
              required
            />
          </div>
          {askCode && (
            <div>
              <label style={LABEL} htmlFor="reauth-code">Code</label>
              <input
                id="reauth-code"
                type="text"
                style={CODE_INPUT}
                value={code}
                onChange={(e) => setCode(e.target.value)}
                autoComplete="one-time-code"
                autoCapitalize="none" spellCheck={false}
                maxLength={32}
                aria-describedby="reauth-code-help"
                required
              />
              <span id="reauth-code-help" style={HELPER}>
                The 6-digit code from your authenticator app, or one of your backup codes.
                Each code works only once: if you just used the code the app shows, wait for the next one.
              </span>
            </div>
          )}
          {error && <p role="alert" style={ERROR_TEXT}>{error}</p>}
        </div>
        <div style={BUTTON_ROW}>
          <button type="button" style={BUTTON_SECONDARY} onClick={onCancel}>Cancel</button>
          <button
            type="submit"
            disabled={busy}
            style={disabledStyle(
              danger ? { ...BUTTON_PRIMARY, background: 'var(--fujin-status-danger)', borderColor: 'var(--fujin-status-danger)' } : BUTTON_PRIMARY,
              busy,
            )}
          >
            {busy ? 'Checking…' : confirmLabel}
          </button>
        </div>
      </form>
    </Modal>
  );
}

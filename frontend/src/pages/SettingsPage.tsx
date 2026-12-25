import { type FormEvent, type ReactNode, useCallback, useEffect, useRef, useState } from 'react';
import { useAuth } from '../context/AuthContext';
import { ApiError } from '../api/client';
import { Switch, Tabs } from '@mantine/core';
import { ReauthDialog, type ReauthInput } from '../components/ReauthDialog';
import { ConfirmDialog } from '../components/ConfirmDialog';
import { TwoStepSection } from '../components/TwoStepSection';
import { DevicesSection } from '../components/DevicesSection';
import { BindShell }    from '../components/BindShell';
import { SectionHeader } from '../fujin/components/SectionHeader';
import { FormShell }     from '../fujin/components/FormShell';
import { useToast }      from '../fujin/components/FujinToastProvider';
import type { SettingsConfig, SettingsData } from '../api/endpoints';
import { settings } from '../api/endpoints';
import { PASSWORD_HINT, PASSWORD_MAX_LENGTH, PASSWORD_MIN_LENGTH, checkNewPassword } from '../passwordRules';

const LABEL: React.CSSProperties = {
  display:      'block',
  fontFamily:   'inherit',
  fontSize:     12,
  fontWeight:   600,
  color:        'var(--fujin-text-secondary)',
  marginBottom: 4,
};

const INPUT: React.CSSProperties = {
  display:     'block',
  width:       '100%',
  fontFamily:  'inherit',
  fontSize:    13,
  color:       'var(--fujin-text-primary)',
  background:  'var(--fujin-bg-elevated)',
  border:      '1px solid var(--fujin-border-subtle)',
  padding:     '6px 10px',
  outline:     'none',
  boxSizing:   'border-box',
};

const HELPER: React.CSSProperties = {
  display:    'block',
  marginTop:  4,
  fontSize:   11,
  color:      'var(--fujin-text-muted)',
};

const LOCKED_BADGE: React.CSSProperties = {
  marginLeft:    8,
  padding:       '1px 6px',
  fontSize:      10,
  fontWeight:    600,
  textTransform: 'uppercase',
  letterSpacing: '0.08em',
  color:         'var(--fujin-text-muted)',
  border:        '1px solid var(--fujin-border-subtle)',
};

// A fieldset that only groups: disabling it disables every control inside,
// the forms' submit buttons included.
const FIELDSET: React.CSSProperties = {
  border:   'none',
  margin:   0,
  padding:  0,
  minWidth: 0,
};

const LOAD_NOTICE: React.CSSProperties = {
  display:    'flex',
  flexWrap:   'wrap',
  alignItems: 'center',
  gap:        12,
  margin:     '16px 0 0',
  padding:    '8px 12px',
  fontSize:   12,
  background: 'var(--fujin-bg-elevated)',
  border:     '1px solid var(--fujin-border-subtle)',
  color:      'var(--fujin-text-secondary)',
};

const SMALL_BUTTON: React.CSSProperties = {
  fontFamily: 'inherit',
  fontSize:   12,
  padding:    '4px 12px',
  cursor:     'pointer',
  border:     '1px solid var(--fujin-interactive-default)',
  background: 'var(--fujin-interactive-default)',
  color:      'var(--fujin-text-primary)',
};

// What an input needs to be tied to its label and its help text.
interface FieldControl {
  id:                 string;
  'aria-describedby'?: string;
}

function Field({ id, label, helper, pinnedNote, children }: {
  id:          string;
  label:       string;
  helper?:     string;
  pinnedNote?: string;
  children:    (control: FieldControl) => ReactNode;
}) {
  const described = [helper && `${id}-help`, pinnedNote && `${id}-pinned`].filter(Boolean).join(' ');
  return (
    <div>
      <label style={LABEL} htmlFor={id}>
        {label}
        {pinnedNote && <span style={LOCKED_BADGE}>Locked</span>}
      </label>
      {children({ id, 'aria-describedby': described || undefined })}
      {helper && <span id={`${id}-help`} style={HELPER}>{helper}</span>}
      {pinnedNote && <span id={`${id}-pinned`} style={HELPER}>{pinnedNote}</span>}
    </div>
  );
}

// The two settings that need the password before they can be turned off.
type ProtectionKey = 'BIND_AUTH_ENABLED' | 'BIND_IP_FILTER';

interface PendingSave {
  payload:      Partial<SettingsConfig>;
  totpRequired: boolean;
}

type LoadState = 'loading' | 'loaded' | 'failed';

export default function SettingsPage() {
  const { authEnabled, refresh, signedOut, totpEnabled, username } = useAuth();
  const toast = useToast();
  const [data,           setData]           = useState<SettingsData | null>(null);
  const [loadState,      setLoadState]      = useState<LoadState>('loading');
  const [loadProblem,    setLoadProblem]    = useState('');
  const [cfg,            setCfg]            = useState<Partial<SettingsConfig>>({});
  const [trackersText,   setTrackersText]   = useState('');
  // The tracker list as the server last confirmed it.
  const [savedTrackers,  setSavedTrackers]  = useState('');
  const [confirmClear,   setConfirmClear]   = useState(false);
  const [savingCfg,      setSavingCfg]      = useState(false);
  const [savingTrackers, setSavingTrackers] = useState(false);
  const [savingPwd,      setSavingPwd]      = useState(false);
  const [pwdFields,      setPwdFields]      = useState({ current: '', next: '', confirm: '', code: '' });
  const [pwdNotice,      setPwdNotice]      = useState('');
  const [pendingSave,    setPendingSave]    = useState<PendingSave | null>(null);
  const [switching,      setSwitching]      = useState<ProtectionKey | null>(null);
  // Only the newest load may change the page.
  const loadSeq = useRef(0);
  const trackersEdited = useRef(false);

  const loaded = loadState === 'loaded';

  // Saving is blocked until the settings have loaded: a form filled from a
  // failed load would send blanks (an empty tracker list removes every
  // tracker). Anything typed before a load finishes is kept.
  const load = useCallback(async () => {
    const seq = ++loadSeq.current;
    setLoadState('loading');
    try {
      const d = await settings.get();
      if (seq !== loadSeq.current) return;
      setData(d);
      setCfg((prev) => ({ ...d.config, ...prev }));
      setSavedTrackers(d.trackers_text);
      if (!trackersEdited.current) setTrackersText(d.trackers_text);
      setLoadState('loaded');
    } catch (err) {
      if (seq !== loadSeq.current) return;
      // BIND's own reason, for example a damaged settings file.
      setLoadProblem(err instanceof ApiError ? err.message : 'Check the connection and try again.');
      setLoadState('failed');
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  const pinned = data?.pinned ?? [];
  const isPinned = (key: keyof SettingsConfig) => pinned.includes(key);

  // Saves settings. When the server asks for the password first (turning
  // off sign-in or the IP filter), the re-check dialog opens instead and
  // nothing changes on the page until it succeeds.
  const saveConfig = async (payload: Partial<SettingsConfig>) => {
    try {
      const res = await settings.save(payload);
      if (res.ok) {
        // Keep a baseline for this tab. Resending its untouched fields could
        // overwrite a later save from another browser. Store only masked proxies.
        setData((prev) => {
          if (!prev) return prev;
          const config = { ...prev.config };
          for (const key of Object.keys(payload) as (keyof SettingsConfig)[]) {
            config[key] = key === 'BIND_PROXY' || key === 'BIND_PROXIES'
              ? res.masked_proxies?.[key] ?? ''
              : payload[key] ?? '';
          }
          return { ...prev, config, proxy_problem: res.proxy_problem };
        });
        setCfg((prev) => {
          const next = { ...prev };
          // Preserve edits made while the request was in flight.
          for (const key of Object.keys(payload) as (keyof SettingsConfig)[]) {
            if (key === 'BIND_PROXY' || key === 'BIND_PROXIES') {
              if (prev[key] === payload[key]) next[key] = res.masked_proxies?.[key] ?? '';
            } else if (key === 'BIND_AUTH_ENABLED' || key === 'BIND_IP_FILTER') {
              next[key] = payload[key];
            }
          }
          return next;
        });
      }
      toast.show({ status: res.ok ? 'success' : 'danger', message: res.message });
      if (res.ok) await refresh();
    } catch (err) {
      if (err instanceof ApiError && err.body.reauth_required) {
        setPendingSave({ payload, totpRequired: Boolean(err.body.totp_required) });
        return;
      }
      if (err instanceof ApiError && err.status === 401) return;
      toast.show({ status: 'danger', message: err instanceof Error ? err.message : 'Save failed.' });
    }
  };

  const confirmPendingSave = async ({ password, code }: ReauthInput) => {
    if (!pendingSave) return;
    const res = await settings.save(pendingSave.payload, {
      current_password: password,
      totp_code:        code || undefined,
    });
    setCfg((prev) => ({ ...prev, ...pendingSave.payload }));
    setPendingSave(null);
    toast.show({ status: res.ok ? 'success' : 'danger', message: res.message });
    await refresh();
  };

  const handleConfig = async (e: FormEvent, keys: (keyof SettingsConfig)[]) => {
    e.preventDefault();
    if (!loaded) return;
    setSavingCfg(true);
    try {
      const toSave = Object.fromEntries(
        keys.filter((key) => !isPinned(key) && cfg[key] !== data?.config[key])
          .map((key) => [key, cfg[key]]),
      );
      if (Object.keys(toSave).length === 0) {
        toast.show({ status: 'success', message: 'No changes to save.' });
        return;
      }
      await saveConfig(toSave);
    } finally {
      setSavingCfg(false);
    }
  };

  const toggleProtection = async (key: ProtectionKey, on: boolean) => {
    if (!loaded) return;
    setSwitching(key);
    try {
      await saveConfig({ [key]: on ? 'true' : 'false' });
    } finally {
      setSwitching(null);
    }
  };

  const saveTrackers = async (text: string) => {
    setSavingTrackers(true);
    try {
      const res = await settings.trackers(text);
      if (res.ok) setSavedTrackers(text);
      toast.show({ status: res.ok ? 'success' : 'danger', message: res.message });
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) return;
      toast.show({ status: 'danger', message: err instanceof Error ? err.message : 'Save failed.' });
    } finally {
      setSavingTrackers(false);
    }
  };

  const handleTrackers = async (e: FormEvent) => {
    e.preventDefault();
    if (!loaded) return;
    // An empty list removes every saved tracker from every magnet link.
    // Ask first; that must never happen by accident.
    if (!trackersText.trim() && savedTrackers.trim()) {
      setConfirmClear(true);
      return;
    }
    await saveTrackers(trackersText);
  };

  const confirmClearTrackers = async () => {
    await saveTrackers('');
    setConfirmClear(false);
  };

  const handlePassword = async (e: FormEvent) => {
    e.preventDefault();
    setPwdNotice('');
    const problem = checkNewPassword(pwdFields.next, username)
      || (pwdFields.next !== pwdFields.confirm ? 'New passwords do not match.' : '')
      || (totpEnabled && !pwdFields.code.trim() ? 'Enter the code from your authenticator app, or a backup code.' : '');
    if (problem) {
      toast.show({ status: 'danger', message: problem });
      return;
    }
    setSavingPwd(true);
    try {
      const res = await settings.password(
        pwdFields.current, pwdFields.next, pwdFields.confirm, pwdFields.code.trim() || undefined,
      );
      if (res.ok) {
        setPwdFields({ current: '', next: '', confirm: '', code: '' });
        if (authEnabled) {
          // The server ended every session, this one included.
          signedOut('Your password was changed and every device was signed out. Sign in with the new password.');
          return;
        }
        // With sign-in off this page stays open, so say here that it worked.
        setPwdNotice(
          'Password changed. Sign-in is turned off, so this page stays open. '
          + 'Use the new password when sign-in is turned on again.',
        );
        toast.show({ status: 'success', message: res.message || 'Password changed.' });
        await refresh();
        return;
      }
      toast.show({ status: 'danger', message: res.message });
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) return;
      setPwdFields((p) => ({ ...p, current: '', code: '' }));
      toast.show({ status: 'danger', message: err instanceof Error ? err.message : 'Change failed.' });
    } finally {
      setSavingPwd(false);
    }
  };

  const c = (key: keyof SettingsConfig) => cfg[key] ?? data?.config[key] ?? '';
  const PINNED_NOTE =
    "Set on the container. Change it in the container's variables, then recreate the container.";
  const pinnedNote = (key: keyof SettingsConfig) => (isPinned(key) ? PINNED_NOTE : undefined);
  const isOn = (key: ProtectionKey) => String(c(key)).trim().toLowerCase() !== 'false';
  const set = (key: keyof SettingsConfig) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setCfg((prev) => ({ ...prev, [key]: e.target.value }));
  const setPwd = (key: keyof typeof pwdFields) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setPwdFields((p) => ({ ...p, [key]: e.target.value }));

  return (
    <BindShell>
      <SectionHeader title="Settings" description="Configure BIND daemon behaviour." />

      {loadState === 'loading' && (
        <p role="status" style={LOAD_NOTICE}>Loading settings…</p>
      )}
      {loadState === 'failed' && (
        <div role="alert" style={{ ...LOAD_NOTICE, borderColor: 'var(--fujin-status-danger)' }}>
          <span style={{ flex: 1, minWidth: 200 }}>
            Settings could not be loaded, so they cannot be saved yet. Nothing was changed.
            {' '}{loadProblem}
          </span>
          <button type="button" style={SMALL_BUTTON} onClick={() => { void load(); }}>
            Retry
          </button>
        </div>
      )}

      {data?.proxy_problem && (
        <p role="status" style={{ ...LOAD_NOTICE, borderColor: 'var(--fujin-status-warning)' }}>
          {data.proxy_problem}
        </p>
      )}

      <div style={{ marginTop: 20 }}>
        {/* The devices list is fetched again each time its tab is opened. */}
        <Tabs defaultValue="scraping" variant="outline" keepMounted={false}>
          <Tabs.List>
            <Tabs.Tab value="scraping">Scraping</Tabs.Tab>
            <Tabs.Tab value="network">Network</Tabs.Tab>
            <Tabs.Tab value="trackers">Trackers</Tabs.Tab>
            <Tabs.Tab value="access">Access &amp; Security</Tabs.Tab>
            <Tabs.Tab value="devices">Devices</Tabs.Tab>
          </Tabs.List>

          {/* ── Scraping ─────────────────────────────────────────────────── */}
          <Tabs.Panel value="scraping" pt="md" keepMounted>
            <fieldset disabled={!loaded} style={FIELDSET}>
              <FormShell onSubmit={(e) => handleConfig(e, ['ABB_URL', 'SCRAPE_INTERVAL', 'BASE_URL', 'BIND_JOB_TIMEOUT'])} submitLabel="Save" loading={savingCfg}>
                <Field id="set-abb-url" pinnedNote={pinnedNote('ABB_URL')} label="Target URL" helper="AudioBookBay domain (e.g., http://audiobookbay.lu)">
                  {(p) => <input {...p} type="url" style={INPUT} disabled={isPinned('ABB_URL')} value={c('ABB_URL')} onChange={set('ABB_URL')} required />}
                </Field>
                <Field id="set-scrape-interval" pinnedNote={pinnedNote('SCRAPE_INTERVAL')} label="Scraping Interval (minutes)" helper="How often to check for new content (15–1440 min)">
                  {(p) => <input {...p} type="number" style={INPUT} disabled={isPinned('SCRAPE_INTERVAL')} value={c('SCRAPE_INTERVAL')} onChange={set('SCRAPE_INTERVAL')} min={15} max={1440} required />}
                </Field>
                <Field id="set-base-url" pinnedNote={pinnedNote('BASE_URL')} label="RSS Base URL Override (optional)" helper="Override auto-detected RSS feed URL">
                  {(p) => <input {...p} type="text" style={INPUT} disabled={isPinned('BASE_URL')} value={c('BASE_URL')} onChange={set('BASE_URL')} placeholder="http://bind.mydomain.com" />}
                </Field>
                <Field id="set-job-timeout" pinnedNote={pinnedNote('BIND_JOB_TIMEOUT')} label="Job Timeout (seconds)" helper="Maximum scrape job duration (60–86400). Default: 3600.">
                  {(p) => <input {...p} type="number" style={INPUT} disabled={isPinned('BIND_JOB_TIMEOUT')} value={c('BIND_JOB_TIMEOUT')} onChange={set('BIND_JOB_TIMEOUT')} min={60} max={86400} required />}
                </Field>
              </FormShell>
            </fieldset>
          </Tabs.Panel>

          {/* ── Network ──────────────────────────────────────────────────── */}
          <Tabs.Panel value="network" pt="md" keepMounted>
            <fieldset disabled={!loaded} style={FIELDSET}>
              <FormShell onSubmit={(e) => handleConfig(e, ['BIND_PROXY', 'BIND_PROXIES', 'CIRCUIT_BREAKER_THRESHOLD', 'CIRCUIT_BREAKER_COOLDOWN'])} submitLabel="Save" loading={savingCfg}>
                <Field id="set-proxy" pinnedNote={pinnedNote('BIND_PROXY')} label="Proxy (optional)" helper="HTTP/SOCKS5. BIND contacts the source directly first and uses this proxy only if that fails. It does not hide your address.">
                  {(p) => <input {...p} type="text" style={INPUT} disabled={isPinned('BIND_PROXY')} value={c('BIND_PROXY')} onChange={set('BIND_PROXY')} placeholder="socks5://user:pass@proxy:1080" />}
                </Field>
                <Field id="set-proxies" pinnedNote={pinnedNote('BIND_PROXIES')} label="Proxy List (optional)" helper="Comma-separated proxy URLs, used in turn in the same way. Overrides the single proxy above.">
                  {(p) => <input {...p} type="text" style={INPUT} disabled={isPinned('BIND_PROXIES')} value={c('BIND_PROXIES')} onChange={set('BIND_PROXIES')} placeholder="socks5://..., http://..." />}
                </Field>
                <Field id="set-cb-threshold" pinnedNote={pinnedNote('CIRCUIT_BREAKER_THRESHOLD')} label="Circuit Breaker — Failure Threshold" helper="Failures before cooldown (1–10)">
                  {(p) => <input {...p} type="number" style={INPUT} disabled={isPinned('CIRCUIT_BREAKER_THRESHOLD')} value={c('CIRCUIT_BREAKER_THRESHOLD')} onChange={set('CIRCUIT_BREAKER_THRESHOLD')} min={1} max={10} required />}
                </Field>
                <Field id="set-cb-cooldown" pinnedNote={pinnedNote('CIRCUIT_BREAKER_COOLDOWN')} label="Circuit Breaker — Cooldown (seconds)" helper="Wait time after failures (60–3600)">
                  {(p) => <input {...p} type="number" style={INPUT} disabled={isPinned('CIRCUIT_BREAKER_COOLDOWN')} value={c('CIRCUIT_BREAKER_COOLDOWN')} onChange={set('CIRCUIT_BREAKER_COOLDOWN')} min={60} max={3600} required />}
                </Field>
              </FormShell>
            </fieldset>
          </Tabs.Panel>

          {/* ── Trackers ─────────────────────────────────────────────────── */}
          <Tabs.Panel value="trackers" pt="md" keepMounted>
            <fieldset disabled={!loaded} style={FIELDSET}>
              <FormShell onSubmit={handleTrackers} submitLabel="Update Trackers" loading={savingTrackers}>
                <Field id="set-trackers" label="Magnet Trackers" helper="One tracker URL per line. Supported: udp://, http://, https://. Changes apply retroactively. An empty list removes every tracker.">
                  {(p) => (
                    <textarea
                      {...p}
                      style={{ ...INPUT, fontFamily: 'monospace', height: 160, resize: 'vertical' }}
                      value={trackersText}
                      onChange={(e) => { trackersEdited.current = true; setTrackersText(e.target.value); }}
                      placeholder={'udp://...\nhttp://...'}
                    />
                  )}
                </Field>
              </FormShell>
            </fieldset>
          </Tabs.Panel>

          {/* ── Access & Security ────────────────────────────────────────── */}
          <Tabs.Panel value="access" pt="md" keepMounted>
            <div style={{ background: 'var(--fujin-bg-surface)', border: '1px solid var(--fujin-border-subtle)', padding: 16, display: 'flex', flexDirection: 'column', gap: 20 }}>
              <div>
                <Switch
                  checked={isOn('BIND_AUTH_ENABLED')}
                  disabled={isPinned('BIND_AUTH_ENABLED') || switching !== null || !loaded}
                  onChange={(e) => { void toggleProtection('BIND_AUTH_ENABLED', e.currentTarget.checked); }}
                  label="Require sign-in"
                  aria-describedby="auth-switch-help"
                />
                <span id="auth-switch-help" style={{ ...HELPER, fontSize: 12, marginLeft: 50 }}>
                  Everyone must sign in to see BIND. Turning it off lets anyone who can reach BIND use it and change its settings; never do that when BIND can be reached from the internet. Turning it off needs your password.
                </span>
                {isPinned('BIND_AUTH_ENABLED') && <span style={HELPER}>{PINNED_NOTE}</span>}
              </div>
              <div>
                <Switch
                  checked={isOn('BIND_IP_FILTER')}
                  disabled={isPinned('BIND_IP_FILTER') || switching !== null || !loaded}
                  onChange={(e) => { void toggleProtection('BIND_IP_FILTER', e.currentTarget.checked); }}
                  label="IP filter"
                  aria-describedby="ipf-switch-help"
                />
                <span id="ipf-switch-help" style={{ ...HELPER, fontSize: 12, marginLeft: 50 }}>
                  Only addresses on your home network (and any you allowed) can open BIND. Turn it off only on a network nobody else can reach. Turning it off needs your password.
                </span>
                {isPinned('BIND_IP_FILTER') && <span style={HELPER}>{PINNED_NOTE}</span>}
              </div>
            </div>

            <div style={{ marginTop: 32, paddingTop: 24, borderTop: '1px solid var(--fujin-border-subtle)' }}>
              <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--fujin-text-secondary)', marginBottom: 12, textTransform: 'uppercase', letterSpacing: '0.08em' }}>
                Change Password
              </div>
              <p style={{ ...HELPER, fontSize: 12, margin: '0 0 12px' }}>
                {authEnabled
                  ? 'Changing the password signs out every device, this one included.'
                  : 'Sign-in is turned off, so this page stays open after the change. The new password is needed once sign-in is turned on again.'}
              </p>
              {pwdNotice && (
                <p role="status" style={{ ...LOAD_NOTICE, margin: '0 0 12px', borderColor: 'var(--fujin-status-success)', color: 'var(--fujin-text-primary)' }}>
                  {pwdNotice}
                </p>
              )}
              <FormShell onSubmit={handlePassword} submitLabel="Change Password" loading={savingPwd}>
                <Field id="pwd-current" label="Current Password">
                  {(p) => <input {...p} type="password" style={INPUT} value={pwdFields.current} onChange={setPwd('current')} autoComplete="current-password" required />}
                </Field>
                <Field id="pwd-new" label="New Password" helper={PASSWORD_HINT}>
                  {(p) => <input {...p} type="password" style={INPUT} value={pwdFields.next} onChange={setPwd('next')} autoComplete="new-password" minLength={PASSWORD_MIN_LENGTH} maxLength={PASSWORD_MAX_LENGTH} required />}
                </Field>
                <Field id="pwd-confirm" label="Confirm New Password">
                  {(p) => <input {...p} type="password" style={INPUT} value={pwdFields.confirm} onChange={setPwd('confirm')} autoComplete="new-password" minLength={PASSWORD_MIN_LENGTH} maxLength={PASSWORD_MAX_LENGTH} required />}
                </Field>
                {totpEnabled && (
                  <Field id="pwd-code" label="Code" helper="The 6-digit code from your authenticator app, or one of your backup codes. Each code works only once.">
                    {(p) => <input {...p} type="text" style={{ ...INPUT, fontFamily: 'monospace' }} value={pwdFields.code} onChange={setPwd('code')} autoComplete="one-time-code" autoCapitalize="none" spellCheck={false} maxLength={32} required />}
                  </Field>
                )}
              </FormShell>
            </div>

            <TwoStepSection />
          </Tabs.Panel>

          {/* ── Signed-in devices ────────────────────────────────────────── */}
          <Tabs.Panel value="devices" pt="md">
            <DevicesSection />
          </Tabs.Panel>

        </Tabs>
      </div>

      <ConfirmDialog
        opened={confirmClear}
        title="Remove every tracker?"
        confirmLabel="Remove all trackers"
        onCancel={() => setConfirmClear(false)}
        onConfirm={confirmClearTrackers}
      >
        The list is empty. Saving it removes every tracker from every magnet link BIND serves.
        Cancel to keep editing; the saved list stays as it is.
      </ConfirmDialog>

      <ReauthDialog
        opened={pendingSave !== null}
        title="Confirm it is you"
        codeRequired={pendingSave?.totpRequired ?? totpEnabled}
        confirmLabel="Turn off"
        danger
        onCancel={() => setPendingSave(null)}
        onConfirm={confirmPendingSave}
      >
        {pendingSave?.payload.BIND_AUTH_ENABLED === 'false'
          ? 'Turning off sign-in lets anyone who can reach BIND use it and change its settings. Enter your password to go on.'
          : 'Turning off the IP filter lets any address that can reach BIND open it. Enter your password to go on.'}
      </ReauthDialog>
    </BindShell>
  );
}

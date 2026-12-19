import { type FormEvent, useEffect, useState } from 'react';
import { useAuth } from '../context/AuthContext';
import { ApiError } from '../api/client';
import { Switch, Tabs } from '@mantine/core';
import { ReauthDialog, type ReauthInput } from '../components/ReauthDialog';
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

function Field({ label, helper, pinnedNote, htmlFor, children }: { label: string; helper?: string; pinnedNote?: string; htmlFor?: string; children: React.ReactNode }) {
  return (
    <div>
      <label style={LABEL} htmlFor={htmlFor}>
        {label}
        {pinnedNote && <span style={LOCKED_BADGE}>Locked</span>}
      </label>
      {children}
      {helper && <span style={HELPER}>{helper}</span>}
      {pinnedNote && <span style={HELPER}>{pinnedNote}</span>}
    </div>
  );
}

// The two settings that need the password before they can be turned off.
type ProtectionKey = 'BIND_AUTH_ENABLED' | 'BIND_IP_FILTER';

interface PendingSave {
  payload:      Partial<SettingsConfig>;
  totpRequired: boolean;
}

export default function SettingsPage() {
  const { refresh, signedOut, totpEnabled, username } = useAuth();
  const toast = useToast();
  const [data,           setData]           = useState<SettingsData | null>(null);
  const [cfg,            setCfg]            = useState<Partial<SettingsConfig>>({});
  const [trackersText,   setTrackersText]   = useState('');
  const [savingCfg,      setSavingCfg]      = useState(false);
  const [savingTrackers, setSavingTrackers] = useState(false);
  const [savingPwd,      setSavingPwd]      = useState(false);
  const [pwdFields,      setPwdFields]      = useState({ current: '', next: '', confirm: '', code: '' });
  const [pendingSave,    setPendingSave]    = useState<PendingSave | null>(null);
  const [switching,      setSwitching]      = useState<ProtectionKey | null>(null);

  useEffect(() => {
    settings.get().then((d) => {
      setData(d);
      setCfg(d.config);
      setTrackersText(d.trackers_text);
    }).catch(() => {
      toast.show({ status: 'danger', title: 'Load failed', message: 'Could not load settings.' });
    });
  }, [toast]);

  const pinned = data?.pinned ?? [];
  const isPinned = (key: keyof SettingsConfig) => pinned.includes(key);

  // Saves settings. When the server asks for the password first (turning
  // off sign-in or the IP filter), the re-check dialog opens instead and
  // nothing changes on the page until it succeeds.
  const saveConfig = async (payload: Partial<SettingsConfig>) => {
    try {
      const res = await settings.save(payload);
      if (res.ok) {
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
    setSavingCfg(true);
    try {
      const toSave = Object.fromEntries(
        keys.filter((key) => !isPinned(key)).map((key) => [key, cfg[key]]),
      );
      await saveConfig(toSave);
    } finally {
      setSavingCfg(false);
    }
  };

  const toggleProtection = async (key: ProtectionKey, on: boolean) => {
    setSwitching(key);
    try {
      await saveConfig({ [key]: on ? 'true' : 'false' });
    } finally {
      setSwitching(null);
    }
  };

  const handleTrackers = async (e: FormEvent) => {
    e.preventDefault();
    setSavingTrackers(true);
    try {
      const res = await settings.trackers(trackersText);
      toast.show({ status: res.ok ? 'success' : 'danger', message: res.message });
    } catch (err) {
      toast.show({ status: 'danger', message: err instanceof Error ? err.message : 'Save failed.' });
    } finally {
      setSavingTrackers(false);
    }
  };

  const handlePassword = async (e: FormEvent) => {
    e.preventDefault();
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
        // The server ended every session, this one included.
        setPwdFields({ current: '', next: '', confirm: '', code: '' });
        signedOut('Your password was changed and every device was signed out. Sign in with the new password.');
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
  const isOn = (key: ProtectionKey) => String(c(key)).trim().toLowerCase() !== 'false';
  const set = (key: keyof SettingsConfig) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setCfg((prev) => ({ ...prev, [key]: e.target.value }));

  return (
    <BindShell>
      <SectionHeader title="Settings" description="Configure BIND daemon behaviour." />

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
            <FormShell onSubmit={(e) => handleConfig(e, ['ABB_URL', 'SCRAPE_INTERVAL', 'BASE_URL', 'BIND_JOB_TIMEOUT'])} submitLabel="Save" loading={savingCfg}>
              <Field pinnedNote={isPinned('ABB_URL') ? PINNED_NOTE : undefined} label="Target URL" helper="AudioBookBay domain (e.g., http://audiobookbay.lu)">
                <input type="url" style={INPUT} disabled={isPinned('ABB_URL')} value={c('ABB_URL')} onChange={set('ABB_URL')} required />
              </Field>
              <Field pinnedNote={isPinned('SCRAPE_INTERVAL') ? PINNED_NOTE : undefined} label="Scraping Interval (minutes)" helper="How often to check for new content (15–1440 min)">
                <input type="number" style={INPUT} disabled={isPinned('SCRAPE_INTERVAL')} value={c('SCRAPE_INTERVAL')} onChange={set('SCRAPE_INTERVAL')} min={15} max={1440} required />
              </Field>
              <Field pinnedNote={isPinned('BASE_URL') ? PINNED_NOTE : undefined} label="RSS Base URL Override (optional)" helper="Override auto-detected RSS feed URL">
                <input type="text" style={INPUT} disabled={isPinned('BASE_URL')} value={c('BASE_URL')} onChange={set('BASE_URL')} placeholder="http://bind.mydomain.com" />
              </Field>
              <Field pinnedNote={isPinned('BIND_JOB_TIMEOUT') ? PINNED_NOTE : undefined} label="Job Timeout (seconds)" helper="Maximum scrape job duration (60–86400). Default: 3600.">
                <input type="number" style={INPUT} disabled={isPinned('BIND_JOB_TIMEOUT')} value={c('BIND_JOB_TIMEOUT')} onChange={set('BIND_JOB_TIMEOUT')} min={60} max={86400} required />
              </Field>
            </FormShell>
          </Tabs.Panel>

          {/* ── Network ──────────────────────────────────────────────────── */}
          <Tabs.Panel value="network" pt="md" keepMounted>
            <FormShell onSubmit={(e) => handleConfig(e, ['BIND_PROXY', 'BIND_PROXIES', 'CIRCUIT_BREAKER_THRESHOLD', 'CIRCUIT_BREAKER_COOLDOWN'])} submitLabel="Save" loading={savingCfg}>
              <Field pinnedNote={isPinned('BIND_PROXY') ? PINNED_NOTE : undefined} label="Proxy (optional)" helper="HTTP/SOCKS5 proxy for scraping">
                <input type="text" style={INPUT} disabled={isPinned('BIND_PROXY')} value={c('BIND_PROXY')} onChange={set('BIND_PROXY')} placeholder="socks5://user:pass@proxy:1080" />
              </Field>
              <Field pinnedNote={isPinned('BIND_PROXIES') ? PINNED_NOTE : undefined} label="Proxy List (optional)" helper="Comma-separated proxy URLs. Overrides single proxy above.">
                <input type="text" style={INPUT} disabled={isPinned('BIND_PROXIES')} value={c('BIND_PROXIES')} onChange={set('BIND_PROXIES')} placeholder="socks5://..., http://..." />
              </Field>
              <Field pinnedNote={isPinned('CIRCUIT_BREAKER_THRESHOLD') ? PINNED_NOTE : undefined} label="Circuit Breaker — Failure Threshold" helper="Failures before cooldown (1–10)">
                <input type="number" style={INPUT} disabled={isPinned('CIRCUIT_BREAKER_THRESHOLD')} value={c('CIRCUIT_BREAKER_THRESHOLD')} onChange={set('CIRCUIT_BREAKER_THRESHOLD')} min={1} max={10} required />
              </Field>
              <Field pinnedNote={isPinned('CIRCUIT_BREAKER_COOLDOWN') ? PINNED_NOTE : undefined} label="Circuit Breaker — Cooldown (seconds)" helper="Wait time after failures (60–3600)">
                <input type="number" style={INPUT} disabled={isPinned('CIRCUIT_BREAKER_COOLDOWN')} value={c('CIRCUIT_BREAKER_COOLDOWN')} onChange={set('CIRCUIT_BREAKER_COOLDOWN')} min={60} max={3600} required />
              </Field>
            </FormShell>
          </Tabs.Panel>

          {/* ── Trackers ─────────────────────────────────────────────────── */}
          <Tabs.Panel value="trackers" pt="md" keepMounted>
            <FormShell onSubmit={handleTrackers} submitLabel="Update Trackers" loading={savingTrackers}>
              <Field label="Magnet Trackers" helper="One tracker URL per line. Supported: udp://, http://, https://. Changes apply retroactively.">
                <textarea
                  style={{ ...INPUT, fontFamily: 'monospace', height: 160, resize: 'vertical' }}
                  value={trackersText}
                  onChange={(e) => setTrackersText(e.target.value)}
                  placeholder={'udp://...\nhttp://...'}
                />
              </Field>
            </FormShell>
          </Tabs.Panel>

          {/* ── Access & Security ────────────────────────────────────────── */}
          <Tabs.Panel value="access" pt="md" keepMounted>
            <div style={{ background: 'var(--fujin-bg-surface)', border: '1px solid var(--fujin-border-subtle)', padding: 16, display: 'flex', flexDirection: 'column', gap: 20 }}>
              <div>
                <Switch
                  checked={isOn('BIND_AUTH_ENABLED')}
                  disabled={isPinned('BIND_AUTH_ENABLED') || switching !== null || !data}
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
                  disabled={isPinned('BIND_IP_FILTER') || switching !== null || !data}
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
                Changing the password signs out every device, this one included.
              </p>
              <FormShell onSubmit={handlePassword} submitLabel="Change Password" loading={savingPwd}>
                <Field label="Current Password" htmlFor="pwd-current">
                  <input id="pwd-current" type="password" style={INPUT} value={pwdFields.current} onChange={(e) => setPwdFields((p) => ({ ...p, current: e.target.value }))} autoComplete="current-password" required />
                </Field>
                <Field label="New Password" helper={PASSWORD_HINT} htmlFor="pwd-new">
                  <input id="pwd-new" type="password" style={INPUT} value={pwdFields.next} onChange={(e) => setPwdFields((p) => ({ ...p, next: e.target.value }))} autoComplete="new-password" minLength={PASSWORD_MIN_LENGTH} maxLength={PASSWORD_MAX_LENGTH} required />
                </Field>
                <Field label="Confirm New Password" htmlFor="pwd-confirm">
                  <input id="pwd-confirm" type="password" style={INPUT} value={pwdFields.confirm} onChange={(e) => setPwdFields((p) => ({ ...p, confirm: e.target.value }))} autoComplete="new-password" minLength={PASSWORD_MIN_LENGTH} maxLength={PASSWORD_MAX_LENGTH} required />
                </Field>
                {totpEnabled && (
                  <Field label="Code" helper="The 6-digit code from your authenticator app, or one of your backup codes." htmlFor="pwd-code">
                    <input id="pwd-code" type="text" style={{ ...INPUT, fontFamily: 'monospace' }} value={pwdFields.code} onChange={(e) => setPwdFields((p) => ({ ...p, code: e.target.value }))} autoComplete="one-time-code" autoCapitalize="none" spellCheck={false} maxLength={32} required />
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

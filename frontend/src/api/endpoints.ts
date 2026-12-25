import { apiFetch } from './client';

// ── Types ─────────────────────────────────────────────────────────────────────

export interface Magnet {
  info_hash:      string;
  title:          string;
  hash:           string;
  date:           string;
  magnet:         string;
  collected_date: string;
}

export interface DashboardData {
  magnets:        Magnet[];
  magnet_count:   number;
  display_count:  number;
  system_status:  'online' | 'offline' | 'unknown';
  status_message: string;
}

export interface MagnetsData {
  magnets:     Magnet[];
  query:       string;
  page:        number;
  total_pages: number;
  total_count: number;
}

export interface DbStats {
  total:        number;
  today:        number;
  last_7_days:  number;
  last_30_days: number;
  last_date:    string | null;
}

export interface ScrapeRun {
  run_at:    string;
  result:    'success' | 'failure' | 'empty' | 'partial' | 'timeout';
  failed_items: number;
  new_items: number;
  duration:  number;
}

export interface DailyStat {
  date:  string;
  count: number;
}

export interface MetricsData {
  stats:        DbStats;
  runs:         ScrapeRun[];
  success_rate: number | null;
  daily_counts: DailyStat[];
  now:          string;
}

export interface SettingsConfig {
  ABB_URL:                   string;
  SCRAPE_INTERVAL:           string;
  BIND_PROXY:                string;
  BASE_URL:                  string;
  CIRCUIT_BREAKER_THRESHOLD: string;
  CIRCUIT_BREAKER_COOLDOWN:  string;
  BIND_PROXIES:              string;
  BIND_JOB_TIMEOUT:          string;
  BIND_IP_FILTER:            string;
  BIND_AUTH_ENABLED:         string;
  SCRAPING_ENABLED:          string;
}

export interface SettingsData {
  config:        SettingsConfig;
  pinned?:       string[];
  // Says that the proxy setting in effect cannot be used, never its value.
  proxy_problem?: string | null;
  trackers_text: string;
}

export interface LogsData {
  logs:        string[];
  current_log: string;
  log_file:    string;
  line_count:  number;
}

export interface StatsData {
  system_status:   'online' | 'offline' | 'unknown';
  status_message:  string;
  magnet_count:    number;
  recent_magnets:  Magnet[];
  server_time:     string;
  scraping_enabled: boolean;
  target_probe?:   string | null;
}

export interface ApiResult {
  ok:      boolean;
  message: string;
}

export interface MeData {
  authenticated: boolean;
  auth_enabled:  boolean;
  username?:     string | null;
  totp_enabled?: boolean;
  idle_minutes?: number;
  reason?:       'idle' | 'expired';
}

export interface LoginResult {
  ok:                   boolean;
  two_factor_required?: boolean;
}

export interface SessionInfo {
  id:           string;
  current:      boolean;
  created_at:   string | null;
  last_seen_at: string | null;
  ip:           string | null;
  user_agent:   string | null;
}

export interface RememberedDevice {
  id:           string;
  created_at:   string | null;
  last_used_at: string | null;
  ip:           string | null;
  user_agent:   string | null;
}

export interface SessionsData {
  sessions:   SessionInfo[];
  remembered: RememberedDevice[];
}

export interface RevokeResult extends ApiResult {
  current?: boolean;
}

export interface TwoFactorStatus {
  enabled:           boolean;
  backup_codes_left: number;
}

export interface TwoFactorSetup {
  ok:          boolean;
  secret:      string;
  otpauth_uri: string;
}

export interface BackupCodesResult extends ApiResult {
  backup_codes: string[];
}

// The password (and, with two-step sign-in on, a code) asked for before a
// change that weakens protection.
export interface Reauth {
  current_password: string;
  totp_code?:       string;
}

// ── Auth ──────────────────────────────────────────────────────────────────────

export const auth = {
  me:     (background = false) => apiFetch<MeData>('/api/me', { background }),
  login:  (username: string, password: string) =>
    apiFetch<LoginResult>('/api/login', {
      method: 'POST',
      body:   JSON.stringify({ username, password }),
    }),
  loginCode: (code: string) =>
    apiFetch<{ ok: boolean }>('/api/login/2fa', {
      method: 'POST',
      body:   JSON.stringify({ code }),
    }),
  logout: () => apiFetch<{ ok: boolean }>('/api/logout', { method: 'POST' }),
};

// ── Signed-in devices ─────────────────────────────────────────────────────────

export const sessions = {
  list:      () => apiFetch<SessionsData>('/api/sessions'),
  revoke:    (id: string) =>
    apiFetch<RevokeResult>(`/api/sessions/${encodeURIComponent(id)}/revoke`, { method: 'POST' }),
  revokeAll: () => apiFetch<ApiResult>('/api/sessions/revoke-all', { method: 'POST' }),
  forget:    (id: string) =>
    apiFetch<ApiResult>(`/api/devices/${encodeURIComponent(id)}/forget`, { method: 'POST' }),
};

// ── Two-step sign-in ──────────────────────────────────────────────────────────

export const twoFactor = {
  status:  () => apiFetch<TwoFactorStatus>('/api/2fa/status'),
  setup:   (current_password: string) =>
    apiFetch<TwoFactorSetup>('/api/2fa/setup', {
      method: 'POST',
      body:   JSON.stringify({ current_password }),
    }),
  enable:  (code: string) =>
    apiFetch<BackupCodesResult>('/api/2fa/enable', {
      method: 'POST',
      body:   JSON.stringify({ code }),
    }),
  disable: (current_password: string, code: string) =>
    apiFetch<ApiResult>('/api/2fa/disable', {
      method: 'POST',
      body:   JSON.stringify({ current_password, code }),
    }),
  newBackupCodes: (current_password: string, code: string) =>
    apiFetch<BackupCodesResult>('/api/2fa/backup-codes', {
      method: 'POST',
      body:   JSON.stringify({ current_password, code }),
    }),
};

// ── Setup ─────────────────────────────────────────────────────────────────────

export const setup = {
  status: () => apiFetch<{ setup_complete: boolean }>('/api/setup/status'),
  create: (setup_code: string, username: string, password: string, confirm_password: string) =>
    // "message" names old settings that are not valid; the account was created.
    apiFetch<{ ok: boolean; message?: string }>('/api/setup', {
      method: 'POST',
      body:   JSON.stringify({ setup_code, username, password, confirm_password }),
    }),
};

// ── Dashboard ─────────────────────────────────────────────────────────────────

export const dashboard = {
  // The dashboard refreshes on a timer; those refreshes are background ones.
  stats:         (background = false) => apiFetch<StatsData>('/api/stats', { background }),
  triggerScrape: () => apiFetch<ApiResult>('/api/trigger-scrape', { method: 'POST' }),
  enableScraping: () => apiFetch<ApiResult>('/api/scraping/enable', { method: 'POST' }),
};

// ── Magnets ───────────────────────────────────────────────────────────────────

export const magnets = {
  list: (query?: string, page?: number) => {
    const params = new URLSearchParams();
    if (query) params.set('q', query);
    if (page && page > 1) params.set('page', String(page));
    const qs = params.toString();
    return apiFetch<MagnetsData>(`/api/magnets${qs ? `?${qs}` : ''}`);
  },
};

// ── Metrics ───────────────────────────────────────────────────────────────────

export const metrics = {
  get: () => apiFetch<MetricsData>('/api/metrics'),
};

// ── Settings ──────────────────────────────────────────────────────────────────

export const settings = {
  get:      () => apiFetch<SettingsData>('/api/settings'),
  save:     (config: Partial<SettingsConfig>, reauth?: Reauth) =>
    apiFetch<ApiResult & { masked_proxies?: Partial<SettingsConfig>; proxy_problem?: string | null }>('/api/settings', {
      method: 'POST',
      body:   JSON.stringify({ ...config, ...reauth }),
    }),
  trackers: (trackers: string) =>
    apiFetch<ApiResult>('/api/settings/trackers', {
      method: 'POST',
      body:   JSON.stringify({ trackers }),
    }),
  password: (current_password: string, new_password: string, confirm_new_password: string, totp_code?: string) =>
    apiFetch<ApiResult>('/api/settings/password', {
      method: 'POST',
      body:   JSON.stringify({ current_password, new_password, confirm_new_password, totp_code }),
    }),
};

// ── Logs ──────────────────────────────────────────────────────────────────────

export const logs = {
  get: (log: 'security' | 'daemon') =>
    apiFetch<LogsData>(`/api/logs?log=${log}`),
};

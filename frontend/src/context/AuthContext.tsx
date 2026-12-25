import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react';
import { auth, type MeData } from '../api/endpoints';
import { invalidateCsrf, setSignedOutHandler, type SignedOutReason } from '../api/client';

interface AuthState {
  authenticated: boolean;
  authEnabled:   boolean;
  loading:       boolean;
  username:      string;
  totpEnabled:   boolean;
  idleMinutes:   number;
  // One plain sentence for the sign-in page saying why this browser was
  // signed out (or that the account was just created), or '' when there is
  // nothing to say.
  notice:        string;
  noticeTone:    'warning' | 'success';
}

type LogoutStatus = 'idle' | 'pending' | 'failed';

// What a check of the sign-in state with the server found. "unreachable"
// means the server did not answer, so nothing is known.
export type SessionCheck = 'signed-in' | 'signed-out' | 'unreachable';

// The password (and code) was accepted, but the check that follows did not
// confirm the new session. The sign-in page offers to check again rather
// than asking for the password a second time.
export class SessionCheckError extends Error {
  constructor(public readonly result: Exclude<SessionCheck, 'signed-in'>) {
    super(result === 'unreachable'
      ? 'BIND accepted the sign-in, but this page could not confirm it.'
      : 'Sign-in could not be completed. Sign in again.');
    this.name = 'SessionCheckError';
  }
}

interface AuthContextValue extends AuthState {
  // Resolves to true when the password was right and a code is needed next.
  // Throws SessionCheckError when the sign-in was accepted but not confirmed.
  login:       (username: string, password: string) => Promise<boolean>;
  loginCode:   (code: string) => Promise<void>;
  logout:      () => Promise<void>;
  logoutStatus: LogoutStatus;
  dismissLogoutError: () => void;
  refresh:     () => Promise<SessionCheck>;
  // The server has already ended this browser's session (password changed,
  // signed out everywhere); show the sign-in page with this sentence.
  signedOut:   (notice: string) => void;
  // A sentence for the sign-in page (the account was created), as good news
  // unless the tone says otherwise.
  // Kept here, not in the navigation state, because the redirect to the
  // sign-in page that follows setup does not carry navigation state.
  showNotice:  (notice: string, tone?: AuthState['noticeTone']) => void;
  clearNotice: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider');
  return ctx;
}

const DEFAULT_IDLE_MINUTES = 30;
// How often an open page checks, in the background, whether it is still
// signed in. The check does not count as activity.
const CHECK_EVERY_MS = 60_000;

function noticeFor(reason: SignedOutReason, idleMinutes: number): string {
  if (reason === 'idle') return `You were signed out after ${idleMinutes} minutes without activity.`;
  if (reason === 'expired') return 'You were signed out because a sign-in lasts at most 7 days. Sign in again.';
  return 'This browser is no longer signed in. Sign in again.';
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AuthState>({
    authenticated: false,
    authEnabled:   true,
    loading:       true,
    username:      '',
    totpEnabled:   false,
    idleMinutes:   DEFAULT_IDLE_MINUTES,
    notice:        '',
    noticeTone:    'warning',
  });
  const stateRef = useRef(state);
  stateRef.current = state;

  // An older background check may return after a successful sign-out.
  const sessionGeneration = useRef(0);
  const markSignedOut = useCallback((notice: string) => {
    sessionGeneration.current += 1;
    invalidateCsrf();
    setState((s) => ({ ...s, authenticated: false, username: '', notice, noticeTone: 'warning' }));
  }, []);

  const refresh = useCallback(async (background = false): Promise<SessionCheck> => {
    const generation = sessionGeneration.current;
    let data: MeData;
    try {
      data = await auth.me(background);
    } catch {
      setState((s) => ({ ...s, loading: false }));
      return 'unreachable';
    }
    // A sign-out happened while the check was on its way.
    if (generation !== sessionGeneration.current) return 'signed-out';
    setState((s) => {
      const idleMinutes = data.idle_minutes ?? s.idleMinutes;
      // Say why only when this browser was signed in, or when the server
      // says the session ended by time.
      const ended = data.auth_enabled && !data.authenticated && (s.authenticated || Boolean(data.reason));
      return {
        noticeTone:    ended ? 'warning' : s.noticeTone,
        authenticated: data.authenticated,
        authEnabled:   data.auth_enabled,
        loading:       false,
        username:      data.username ?? '',
        totpEnabled:   Boolean(data.totp_enabled),
        idleMinutes,
        notice:        ended ? noticeFor(data.reason, idleMinutes) : s.notice,
      };
    });
    return data.authenticated ? 'signed-in' : 'signed-out';
  }, []);

  // After the server accepted a sign-in: the new session must be confirmed
  // before the page leaves the sign-in form.
  const confirmSignIn = useCallback(async () => {
    const result = await refresh();
    if (result !== 'signed-in') throw new SessionCheckError(result);
  }, [refresh]);

  // Any request refused as signed out sends the page back to sign-in.
  useEffect(() => {
    setSignedOutHandler((reason) => {
      const s = stateRef.current;
      if (!s.authEnabled || !s.authenticated) return;
      markSignedOut(noticeFor(reason, s.idleMinutes));
    });
    return () => setSignedOutHandler(null);
  }, [markSignedOut]);

  useEffect(() => { void refresh(); }, [refresh]);

  // A page left open notices on its own when the session has ended.
  useEffect(() => {
    if (!state.authenticated || !state.authEnabled) return;
    const id = setInterval(() => { void refresh(true); }, CHECK_EVERY_MS);
    return () => clearInterval(id);
  }, [state.authenticated, state.authEnabled, refresh]);

  const login = useCallback(async (username: string, password: string) => {
    const result = await auth.login(username, password);
    // The server starts a new session and a new form token after the
    // password step; drop the cached one so the next request fetches it.
    invalidateCsrf();
    if (result.two_factor_required) return true;
    setState((s) => ({ ...s, notice: '' }));
    await confirmSignIn();
    return false;
  }, [confirmSignIn]);

  const loginCode = useCallback(async (code: string) => {
    await auth.loginCode(code);
    invalidateCsrf();
    setState((s) => ({ ...s, notice: '' }));
    await confirmSignIn();
  }, [confirmSignIn]);

  // Each page mounts a new shell. Keep an in-flight sign-out across navigation.
  const [logoutStatus, setLogoutStatus] = useState<LogoutStatus>('idle');
  const dismissLogoutError = useCallback(() => setLogoutStatus('idle'), []);
  useEffect(() => {
    if (!state.authenticated || !state.authEnabled) setLogoutStatus('idle');
  }, [state.authenticated, state.authEnabled]);

  const logout = useCallback(async () => {
    const generation = sessionGeneration.current;
    setLogoutStatus('pending');
    try {
      const result = await auth.logout();
      if (generation !== sessionGeneration.current) return;
      if (result.ok) {
        markSignedOut('You are signed out.');
        return;
      }
    } catch {
      // A failed request leaves the session unconfirmed, just like a refusal.
    }
    if (generation === sessionGeneration.current && stateRef.current.authenticated && stateRef.current.authEnabled) {
      setLogoutStatus('failed');
    }
  }, [markSignedOut]);

  const clearNotice = useCallback(() => setState((s) => ({ ...s, notice: '' })), []);
  const showNotice  = useCallback(
    (notice: string, tone: AuthState['noticeTone'] = 'success') =>
      setState((s) => ({ ...s, notice, noticeTone: tone })), [],
  );
  const refreshNow  = useCallback(() => refresh(), [refresh]);

  return (
    <AuthContext.Provider
      value={{ ...state, login, loginCode, logout, logoutStatus, dismissLogoutError, refresh: refreshNow, signedOut: markSignedOut, showNotice, clearNotice }}
    >
      {children}
    </AuthContext.Provider>
  );
}

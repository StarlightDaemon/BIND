let _csrfToken: string | null = null;

async function getCsrfToken(): Promise<string> {
  if (_csrfToken) return _csrfToken;
  const res = await fetch('/api/csrf-token');
  if (!res.ok) throw new Error('Failed to fetch CSRF token');
  const data = await res.json() as { csrf_token: string };
  _csrfToken = data.csrf_token;
  return _csrfToken;
}

export function invalidateCsrf(): void {
  _csrfToken = null;
}

// Why a request was refused as signed out: "idle" or "expired" when the
// session ended by time, otherwise undefined.
export type SignedOutReason = 'idle' | 'expired' | undefined;

// Set by the sign-in state (AuthContext): called whenever a request is
// refused because this browser is no longer signed in.
let _onSignedOut: ((reason: SignedOutReason) => void) | null = null;

export function setSignedOutHandler(handler: ((reason: SignedOutReason) => void) | null): void {
  _onSignedOut = handler;
}

// These answer 401 for a wrong password or code; that is not a sign-out.
const SIGN_IN_PATHS = new Set(['/api/login', '/api/login/2fa']);

type FetchOptions = Omit<RequestInit, 'headers'> & {
  headers?:    Record<string, string>;
  // A request the page makes on its own (a timer or poll), not one the
  // user caused. It does not count as activity, so it never keeps a
  // session alive.
  background?: boolean;
};

// The JSON body of a refused request, as far as the page uses it.
export interface ErrorBody {
  ok?:              boolean;
  error?:           string;
  message?:         string;
  reason?:          string;
  reauth_required?: boolean;
  totp_required?:   boolean;
}

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
    public readonly body: ErrorBody = {},
  ) {
    super(message);
    this.name = 'ApiError';
  }
}

async function readBody(res: Response): Promise<ErrorBody | null> {
  try {
    const body: unknown = await res.json();
    return body && typeof body === 'object' ? body as ErrorBody : null;
  } catch {
    return null;
  }
}

export async function apiFetch<T>(path: string, options: FetchOptions = {}): Promise<T> {
  const { background, headers: extraHeaders, ...rest } = options;
  const method = (rest.method ?? 'GET').toUpperCase();
  const needsToken = method !== 'GET' && method !== 'HEAD';

  const send = async (): Promise<Response> => {
    const headers: Record<string, string> = {
      'Content-Type': 'application/json',
      ...extraHeaders,
    };
    if (background) headers['X-BIND-Background'] = '1';
    if (needsToken) headers['X-CSRF-Token'] = await getCsrfToken();
    return fetch(path, { ...rest, headers });
  };

  let res = await send();
  // A refused form token (for example after the server started a new
  // session) answers 403 with reason "csrf" (older servers: without JSON).
  // Fetch a fresh token and try once more. Other 403 answers, such as the
  // Origin check's, carry a message and are shown as they are.
  if (res.status === 403 && needsToken) {
    const refused = await readBody(res.clone());
    if (!refused || refused.reason === 'csrf') {
      invalidateCsrf();
      res = await send();
    }
  }

  if (res.ok) return res.json() as Promise<T>;

  const body = (await readBody(res)) ?? {};
  const message = body.message ?? body.error
    ?? `Something went wrong on the server (error ${res.status}). Try again.`;

  if (res.status === 401) {
    invalidateCsrf();
    if (!SIGN_IN_PATHS.has(path)) {
      const reason = body.reason === 'idle' || body.reason === 'expired' ? body.reason : undefined;
      _onSignedOut?.(reason);
      throw new ApiError(401, 'You are signed out. Sign in again.', body);
    }
    throw new ApiError(401, message, body);
  }
  if (res.status === 403 && !body.message && !body.error) {
    invalidateCsrf();
    throw new ApiError(403, 'The request was refused. Reload the page and try again.', body);
  }
  throw new ApiError(res.status, message, body);
}

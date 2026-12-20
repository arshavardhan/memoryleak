import type { ApiErrorBody } from './contract-types';

const TOKEN_STORAGE_KEY = 'memoryleak_token';

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
  }
}

export function extractAndStoreTokenFromHash(): string | null {
  if (typeof window === 'undefined') return null;
  const hash = window.location.hash;
  if (hash && hash.includes('token=')) {
    const params = new URLSearchParams(hash.slice(1));
    const token = params.get('token');
    if (token) {
      sessionStorage.setItem(TOKEN_STORAGE_KEY, token);
      window.history.replaceState(
        null,
        '',
        window.location.pathname + window.location.search,
      );
      return token;
    }
  }
  return sessionStorage.getItem(TOKEN_STORAGE_KEY);
}

export function getAuthToken(): string | null {
  if (typeof window === 'undefined') return null;
  return sessionStorage.getItem(TOKEN_STORAGE_KEY);
}

export function setAuthToken(token: string | null): void {
  if (typeof window === 'undefined') return;
  if (token) {
    sessionStorage.setItem(TOKEN_STORAGE_KEY, token);
  } else {
    sessionStorage.removeItem(TOKEN_STORAGE_KEY);
  }
}

export function isFixtureMode(): boolean {
  if (import.meta.env.VITE_USE_FIXTURES === 'true') return true;
  if (typeof window !== 'undefined') {
    const override = sessionStorage.getItem('memoryleak_demo_mode');
    if (override === 'true') return true;
    // Default to fixture/demo mode when no local backend token is present so
    // judges & developers can explore the dashboard immediately.
    if (!getAuthToken() && override !== 'false') return true;
  }
  return false;
}

export function setDemoMode(enabled: boolean): void {
  if (typeof window === 'undefined') return;
  sessionStorage.setItem('memoryleak_demo_mode', enabled ? 'true' : 'false');
}

export async function request<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const token = getAuthToken();
  const headers = new Headers(options.headers);
  if (!headers.has('Content-Type') && options.body) {
    headers.set('Content-Type', 'application/json');
  }
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }

  const res = await fetch(path, {
    ...options,
    headers,
  });

  if (!res.ok) {
    let code = `HTTP_${res.status}`;
    let message = res.statusText || 'Request failed';
    try {
      const parsed = (await res.json()) as Partial<ApiErrorBody>;
      if (parsed?.error) {
        code = parsed.error.code || code;
        message = parsed.error.message || message;
      }
    } catch {
      // Ignore JSON parse error on non-JSON error responses
    }
    throw new ApiError(res.status, code, message);
  }

  return (await res.json()) as T;
}

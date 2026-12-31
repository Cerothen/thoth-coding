import { QueryClient } from '@tanstack/react-query';

export const queries = new QueryClient({ defaultOptions: { queries: { staleTime: 10_000, retry: 1 } } });
/** Fetches these again wherever they are on screen. */
export const reload = (...keys: string[]) => void Promise.all(keys.map((k) => queries.invalidateQueries({ queryKey: [k] })));

export class ApiError extends Error {
  constructor(message: string, readonly status: number) { super(message); }
}
/** What went wrong, as the server says it. */
export const reason = (e: unknown) => (e instanceof Error ? e.message : String(e));

// Signed out: the server answers this address with the sign-in page.
const signedOut = () => { location.reload(); throw new ApiError('signed out', 401); };

/** Addresses are relative, because the Hub is served from / and from /hub/. */
export async function api<T = unknown>(path: string, body?: object, signal?: AbortSignal): Promise<T> {
  const r = await fetch(`hub/api/${path}`, body
    ? { method: 'POST', signal, headers: { 'x-thoth-hub': '1', 'content-type': 'application/json' }, body: JSON.stringify(body) }
    : { signal, headers: { 'x-thoth-hub': '1' } });
  if (r.status === 401) signedOut();
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new ApiError(typeof data.detail === 'string' ? data.detail : `HTTP ${r.status}`, r.status);
  return data as T;
}
export async function hubJson<T>(): Promise<T> {
  const r = await fetch('hub.json', { cache: 'no-store' });
  if (r.status === 401) signedOut();
  if (!r.ok) throw new ApiError(`HTTP ${r.status}`, r.status);
  return r.json() as Promise<T>;
}
export const wsUrl = (path: string) => `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}${location.pathname.replace(/[^/]*$/, '')}hub/api/${path}`;
export const at = encodeURIComponent;

export interface Job { id: string; title: string }
/** A thoth command that runs on the server; the `job` window shows it. */
export const startJob = (body: { action: string } & Record<string, unknown>) => api<Job>('jobs', body);

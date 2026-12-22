import { ApiError } from '../../api/client';

export function loadError(what: string, err: unknown): string {
  if (err instanceof ApiError && err.status === 401) {
    return 'Your sign-in has expired. Sign out, sign in again, then reload this page.';
  }
  const reason = err instanceof Error ? ` ${err.message}` : '';
  return `Could not load ${what}.${reason}`;
}

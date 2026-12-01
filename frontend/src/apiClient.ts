import {apiErrorMessage} from './apiError.ts';

export const apiBase = (import.meta.env?.VITE_API_URL ?? '/api').replace(/\/$/, '');

export async function requestResponse(path: string, token: string, init?: RequestInit): Promise<Response> {
  const headers = new Headers(init?.headers);
  if (token && !headers.has('Authorization')) headers.set('Authorization', `Bearer ${token}`);
  if (init?.body && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json');

  const response = await fetch(`${apiBase}${path}`, {...init, headers});
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(apiErrorMessage(body?.detail, `Request failed (${response.status})`));
  }
  return response;
}

export async function request<T>(path: string, token: string, init?: RequestInit): Promise<T> {
  return (await requestResponse(path, token, init)).json();
}

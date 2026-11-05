/** Same-origin calls: Vite proxies /p1 to localhost FastAPI. No Kaggle secrets in React. */
const BASE = (import.meta.env.VITE_API_BASE || '').replace(/\/$/, '');


export class ApiError extends Error {
  constructor(message, status, guidance = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.guidance = guidance;
    this.suggestedKind = guidance?.suggested_kind || null;
  }
}

export async function api(path, { method = 'GET', json, form, signal } = {}) {
  const headers = {};
  if (json !== undefined) headers['Content-Type'] = 'application/json';
  let response;
  try {
    response = await fetch(`${BASE}${path}`, {
      method, headers, credentials: 'same-origin',
      body: form || (json !== undefined ? JSON.stringify(json) : undefined),
      signal, cache: 'no-store',
    });
  } catch (error) {
    if (error.name === 'AbortError') throw error;
    throw new ApiError('Cannot connect to DressMe FastAPI. Start Uvicorn on 127.0.0.1:8000.', 0);
  }
  if (!response.ok) {
    let details = '';
    let guidance = null;
    try {
      const payload = await response.json();
      const info = payload.detail ?? payload;
      details = typeof info === 'string' ? info : (info?.message || JSON.stringify(info));
      if (info && typeof info === 'object' && info.code) guidance = info;
    } catch { details = response.statusText; }
    throw new ApiError(details || `Request failed (${response.status})`, response.status, guidance);
  }
  if (response.status === 204) return null;
  if ((response.headers.get('content-type') || '').startsWith('image/') ||
      (response.headers.get('content-type') || '').startsWith('application/octet-stream')) {
    return response.blob();
  }
  return response.json();
}

export function imageObjectUrl(path, signal) {
  return api(path, { signal }).then(blob => URL.createObjectURL(blob));
}

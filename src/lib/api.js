// Local service client. Writes carry the same-origin token the server injects into the page.
const token = () => document.querySelector('meta[name="gabios-token"]')?.content || '';

export class ApiError extends Error {
  constructor(message, status, payload) {
    super(message);
    this.status = status;
    this.payload = payload;
  }
}

function messageFrom(payload, status) {
  const detail = payload?.detail ?? payload?.error ?? payload;
  if (typeof detail === 'string') return detail;
  if (detail?.error) return detail.error;
  if (Array.isArray(detail)) return detail.map((d) => d.msg || String(d)).join(' · ');
  if (status === 404) return 'Aranan kayıt bulunamadı.';
  if (status === 409) return 'Bu kayıt başka bir yerde değişti. Güncel hâlini açıp tekrar deneyin.';
  if (status >= 500) return 'Yerel servis isteği tamamlayamadı. Servis günlüğüne bakın.';
  return `İstek başarısız oldu (${status}).`;
}

export async function api(path, { method = 'GET', body, signal, timeout = 20000, query } = {}) {
  const url = new URL(path.startsWith('/') ? path : `/api/${path}`, location.origin);
  if (query) {
    for (const [key, value] of Object.entries(query)) {
      if (value !== undefined && value !== null && value !== '' && value !== false) url.searchParams.set(key, value);
    }
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(new DOMException('timeout', 'TimeoutError')), timeout);
  const onAbort = () => controller.abort(signal.reason);
  signal?.addEventListener('abort', onAbort, { once: true });
  try {
    const headers = { Accept: 'application/json' };
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    if (method !== 'GET') headers['X-GabiOS-Token'] = token();
    const response = await fetch(url, { method, headers, body: body === undefined ? undefined : JSON.stringify(body), signal: controller.signal });
    const type = response.headers.get('content-type') || '';
    const payload = type.includes('application/json') ? await response.json() : await response.text();
    if (!response.ok) throw new ApiError(messageFrom(payload, response.status), response.status, payload);
    return payload;
  } catch (error) {
    if (error instanceof ApiError) throw error;
    if (error?.name === 'AbortError' && signal?.aborted) throw error;
    if (error?.name === 'TimeoutError' || controller.signal.reason?.name === 'TimeoutError') {
      throw new ApiError('Yerel servis zamanında yanıt vermedi. Tarama sürüyor olabilir; biraz sonra tekrar deneyin.', 0);
    }
    throw new ApiError('Yerel servise ulaşılamıyor. baslat.bat ile servisi başlatın.', 0);
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener('abort', onAbort);
  }
}

export const post = (path, body, options) => api(path, { ...options, method: 'POST', body: body ?? {} });
export const patch = (path, body, options) => api(path, { ...options, method: 'PATCH', body });
export const del = (path, options) => api(path, { ...options, method: 'DELETE' });

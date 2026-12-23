// Single requests to the local service: writes, and reads that belong to one action. Screens read through the store.
const token = () => document.querySelector('meta[name="gabios-token"]')?.content || '';
let onMoved = () => {};
/** The store wants to know which data a write moved. */
export const whenMoved = (listener) => { onMoved = listener; };

export class ApiError extends Error {
  constructor(message, status, payload) {
    super(message);
    this.status = status;
    this.payload = payload;
  }
}

export function messageFrom(payload, status) {
  const detail = payload?.detail ?? payload?.error ?? payload;
  if (typeof detail === 'string') return detail;
  if (detail?.error) return detail.error;
  if (Array.isArray(detail)) return detail.map((d) => d.msg || String(d)).join(' · ');
  if (status === 404) return 'Aranan kayıt bulunamadı.';
  if (status === 409) return 'Bu kayıt başka bir yerde değişti. Güncel hâlini açıp tekrar deneyin.';
  if (status >= 500) return 'Yerel servis isteği tamamlayamadı. Servis günlüğüne bakın.';
  return `İstek başarısız oldu (${status}).`;
}

export async function api(address, { method = 'GET', body, timeout = 20000 } = {}) {
  const headers = { Accept: 'application/json' };
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  if (method !== 'GET') headers['X-GabiOS-Token'] = token();
  try {
    const response = await fetch(address, { method, headers, body: body === undefined ? undefined : JSON.stringify(body), signal: AbortSignal.timeout(timeout) });
    const moved = response.headers.get('X-Gabios-Moved');
    if (moved) onMoved(Object.fromEntries(moved.split(' ').map((part) => { const [name, count] = part.split('='); return [name, Number(count)]; })));
    const type = response.headers.get('content-type') || '';
    const payload = type.includes('application/json') ? await response.json() : await response.text();
    if (!response.ok) throw new ApiError(messageFrom(payload, response.status), response.status, payload);
    return payload;
  } catch (error) {
    if (error instanceof ApiError) throw error;
    if (error?.name === 'TimeoutError') throw new ApiError('Yerel servis zamanında yanıt vermedi. Tarama sürüyor olabilir; biraz sonra tekrar deneyin.', 0);
    throw new ApiError('Yerel servise ulaşılamıyor. baslat.bat ile servisi başlatın.', 0);
  }
}

export const post = (address, body, options) => api(address, { ...options, method: 'POST', body: body ?? {} });
export const patch = (address, body, options) => api(address, { ...options, method: 'PATCH', body });
export const del = (address, options) => api(address, { ...options, method: 'DELETE' });

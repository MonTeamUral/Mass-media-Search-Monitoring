// Запросы к REST API кабинета. Контракт: contracts/openapi.yaml
// В режиме разработки запросы перехватывает заглушка из src/mocks (см. .env.development).

import { clientHeaders } from './track.js';

const TOKEN_KEY = 'msmm.access_token';

export class ApiError extends Error {
  constructor(status, code, message, field) {
    super(message);
    this.status = status;
    this.code = code;
    this.field = field;
  }
}

// localStorage может быть недоступен (приватный режим), поэтому все обращения в try
export const tokenStore = {
  get() {
    try { return localStorage.getItem(TOKEN_KEY); } catch { return null; }
  },
  set(token) {
    try { localStorage.setItem(TOKEN_KEY, token); } catch { /* вход продержится до перезагрузки */ }
  },
  clear() {
    try { localStorage.removeItem(TOKEN_KEY); } catch { /* нечего очищать */ }
  },
};

// Кабинет подписывается, чтобы при истёкшем токене выйти и отправить на страницу входа
let onUnauthorized = () => {};
export function setUnauthorizedHandler(handler) {
  onUnauthorized = handler;
}

export async function api(path, { method = 'GET', body } = {}) {
  // X-Client и X-Visitor – для журнала действий (api/track.js)
  const headers = { Accept: 'application/json', ...clientHeaders() };
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  const token = tokenStore.get();
  if (token) headers.Authorization = `Bearer ${token}`;

  let response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, 'network', 'Нет связи с сервером. Проверьте подключение и попробуйте ещё раз.');
  }

  if (response.status === 204) return null;
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const error = data?.error;
    if (response.status === 401 && token) onUnauthorized();
    throw new ApiError(
      response.status,
      error?.code ?? 'server_error',
      error?.message ?? 'Сервер не ответил. Попробуйте позже.',
      error?.field,
    );
  }
  return data;
}

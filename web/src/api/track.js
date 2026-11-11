// Журнал действий (#71): кабинет помечает свои запросы и сообщает об открытых страницах и действиях.
// Запросы к API backend пишет в журнал сам, здесь только то, чего по запросам не видно.

const VISITOR_KEY = 'msmm.visitor';
let visitor = null;

// случайный id браузера: так администратор видит посетителей без входа. localStorage может быть недоступен
export function visitorId() {
  if (visitor) return visitor;
  try {
    visitor = localStorage.getItem(VISITOR_KEY);
    if (!visitor) {
      visitor = (crypto.randomUUID ? crypto.randomUUID() : String(Math.random()).slice(2)).slice(0, 36);
      localStorage.setItem(VISITOR_KEY, visitor);
    }
  } catch {
    visitor = visitor || String(Math.random()).slice(2);
  }
  return visitor;
}

// заголовки для всех запросов кабинета к API
export const clientHeaders = () => ({ 'X-Client': 'web', 'X-Visitor': visitorId() });

// адрес страницы без номеров: /event/123 → /event/:id
export const pageName = (pathname) => pathname.replace(/\/\d+(?=\/|$)/g, '/:id') || '/';

// событие в журнал: не ждет ответа и не мешает работе, если сервер недоступен
export function track(kind, name, details = {}) {
  let token = null;
  try { token = localStorage.getItem('msmm.access_token'); } catch { /* без входа */ }
  fetch('/api/events', {
    method: 'POST',
    keepalive: true,
    headers: {
      'Content-Type': 'application/json',
      ...clientHeaders(),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify({ kind, name, details }),
  }).catch(() => {});
}

// Заглушка REST API кабинета по контракту contracts/openapi.yaml.
// Проверки и тексты ошибок такие же, какие должен отдавать backend.
import { delay, http, HttpResponse } from 'msw';
import { INDUSTRIES, STATS, load, save } from './db.js';

const now = () => new Date().toISOString();
const randomHex = (bytes) => Array.from(crypto.getRandomValues(new Uint8Array(bytes)), (b) => b.toString(16).padStart(2, '0')).join('');

const error = (status, code, message, field) =>
  HttpResponse.json({ error: { code, message, ...(field ? { field } : {}) } }, { status });

const publicUser = ({ id, email, created_at }) => ({ id, email, created_at, is_admin: false });

// пользователь по заголовку Authorization или null
function currentUser(request, db) {
  const header = request.headers.get('Authorization') || '';
  const token = header.startsWith('Bearer ') ? header.slice(7) : '';
  const userId = db.sessions[token];
  return db.users.find((user) => user.id === userId) || null;
}

const unauthorized = () => error(401, 'unauthorized', 'Сеанс истёк. Войдите снова.');

function issueSession(db, user) {
  const token = `mock.${randomHex(16)}`;
  db.sessions[token] = user.id;
  save(db);
  return { access_token: token, token_type: 'bearer', expires_in: 604800, user: publicUser(user) };
}

function checkCredentials(body) {
  const email = String(body?.email ?? '').trim().toLowerCase();
  const password = String(body?.password ?? '');
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
    return { failure: error(422, 'validation_error', 'Проверьте адрес почты: в нём должны быть @ и домен.', 'email') };
  }
  if (password.length < 8) {
    return { failure: error(422, 'validation_error', 'Пароль должен быть не короче 8 символов.', 'password') };
  }
  return { email, password };
}

export const handlers = [
  // журнал действий: в заглушке события не сохраняются
  http.post('/api/events', () => new HttpResponse(null, { status: 204 })),

  http.get('/api/health', () => HttpResponse.json({ status: 'ok' })),

  http.post('/api/auth/register', async ({ request }) => {
    await delay(400);
    const db = load();
    const checked = checkCredentials(await request.json().catch(() => null));
    if (checked.failure) return checked.failure;
    if (db.users.some((user) => user.email === checked.email)) {
      return error(409, 'email_taken', 'Эта почта уже зарегистрирована. Войдите с ней или укажите другую.', 'email');
    }
    const user = { id: db.nextId++, email: checked.email, password: checked.password, created_at: now() };
    db.users.push(user);
    return HttpResponse.json(issueSession(db, user), { status: 201 });
  }),

  http.post('/api/auth/login', async ({ request }) => {
    await delay(400);
    const db = load();
    const body = await request.json().catch(() => null);
    const email = String(body?.email ?? '').trim().toLowerCase();
    const user = db.users.find((item) => item.email === email && item.password === body?.password);
    if (!user) return error(401, 'invalid_credentials', 'Неверная почта или пароль. Проверьте раскладку и попробуйте ещё раз.');
    return HttpResponse.json(issueSession(db, user));
  }),

  http.get('/api/me', ({ request }) => {
    const user = currentUser(request, load());
    return user ? HttpResponse.json(publicUser(user)) : unauthorized();
  }),

  http.get('/api/industries', async () => {
    await delay(150);
    return HttpResponse.json(INDUSTRIES);
  }),

  http.get('/api/focus', async ({ request }) => {
    await delay(250);
    const db = load();
    const user = currentUser(request, db);
    if (!user) return unauthorized();
    return HttpResponse.json(db.focus[user.id] ?? { industry_code: null, task_text: '', updated_at: null });
  }),

  http.put('/api/focus', async ({ request }) => {
    // backend при сохранении считает вектор задачи, поэтому отвечает не мгновенно
    await delay(700);
    const db = load();
    const user = currentUser(request, db);
    if (!user) return unauthorized();
    const body = await request.json().catch(() => null);
    const industry = body?.industry_code ?? null;
    const task = String(body?.task_text ?? '').trim();
    if (industry !== null && !INDUSTRIES.some((item) => item.code === industry)) {
      return error(422, 'unknown_industry', 'Такой отрасли нет в списке. Обновите страницу и выберите отрасль заново.', 'industry_code');
    }
    if (task.length > 2000) {
      return error(422, 'validation_error', 'Задача слишком длинная: не больше 2000 символов.', 'task_text');
    }
    db.focus[user.id] = { industry_code: industry, task_text: task, updated_at: now() };
    save(db);
    return HttpResponse.json(db.focus[user.id]);
  }),

  http.get('/api/tokens', async ({ request }) => {
    await delay(250);
    const db = load();
    const user = currentUser(request, db);
    if (!user) return unauthorized();
    const tokens = db.tokens
      .filter((token) => token.user_id === user.id && !token.revoked_at)
      .sort((a, b) => b.created_at.localeCompare(a.created_at))
      .map(({ id, name, created_at, last_used_at }) => ({ id, name, created_at, last_used_at }));
    return HttpResponse.json(tokens);
  }),

  http.post('/api/tokens', async ({ request }) => {
    await delay(400);
    const db = load();
    const user = currentUser(request, db);
    if (!user) return unauthorized();
    const body = await request.json().catch(() => null);
    const name = String(body?.name ?? '').trim();
    if (!name || name.length > 100) {
      return error(422, 'validation_error', 'Назовите ключ: от 1 до 100 символов, например «Рабочий ноутбук».', 'name');
    }
    const token = { id: db.nextId++, user_id: user.id, name, token: `msmm_${randomHex(16)}`, created_at: now(), last_used_at: null, revoked_at: null };
    db.tokens.push(token);
    save(db);
    const { user_id, revoked_at, ...created } = token;
    return HttpResponse.json(created, { status: 201 });
  }),

  http.delete('/api/tokens/:id', async ({ request, params }) => {
    await delay(300);
    const db = load();
    const user = currentUser(request, db);
    if (!user) return unauthorized();
    const token = db.tokens.find((item) => item.id === Number(params.id) && item.user_id === user.id && !item.revoked_at);
    if (!token) return error(404, 'not_found', 'Ключ не найден: возможно, его уже отозвали. Обновите страницу.');
    token.revoked_at = now();
    save(db);
    return new HttpResponse(null, { status: 204 });
  }),

  http.get('/api/stats', async ({ request }) => {
    await delay(300);
    if (!currentUser(request, load())) return unauthorized();
    return HttpResponse.json({
      ...STATS,
      last_collected_at: new Date(Date.now() - 6 * 60 * 1000).toISOString(),
      last_indexed_at: new Date(Date.now() - 4 * 60 * 1000).toISOString(),
    });
  }),
];

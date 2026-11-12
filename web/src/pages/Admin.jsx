import { useEffect, useMemo, useState } from 'react';
import { useApp } from '../AppContext.jsx';
import { useAuth } from '../auth.jsx';
import { api } from '../api/client.js';
import { formatDateTime, formatNumber } from '../format.js';
import Icon from '../components/Icon.jsx';
import { useRemembered } from '../remember.js';

// Аналитика для администратора (#71): кто и как пользуется системой. Данные – журнал действий backend.

const PERIODS = [
  { days: 7, label: '7 дней' },
  { days: 30, label: '30 дней' },
  { days: 90, label: '90 дней' },
];
const TABS = [
  { id: 'overview', label: 'Обзор' },
  { id: 'users', label: 'Пользователи' },
  { id: 'events', label: 'Журнал' },
];
const PAGE_SIZE = 100;
// слова для отбора журнала уходят в запрос, когда администратор перестал печатать
const TYPING_PAUSE = 400;
const QUESTIONS_SHOWN = 8;

// подписи обычными словами вместо адресов и кодов
const CLIENTS = { web: 'Кабинет', bot: 'Telegram-бот', mcp: 'ИИ-ассистенты', api: 'Другие программы' };
const KINDS = { request: 'Обращение', page: 'Страница', action: 'Действие', tool: 'ИИ-ассистент' };
const PAGES = {
  '/': 'Главная',
  '/events': 'События',
  '/map': 'Карта',
  '/event/:id': 'Карточка события',
  '/queries': 'Запросы жителей',
  '/sources': 'Источники',
  '/assistant': 'ИИ-ассистент',
  '/login': 'Вход',
  '/register': 'Регистрация',
  '/cabinet': 'Кабинет',
  '/cabinet/connect': 'Подключение ассистента',
  '/admin': 'Аналитика',
};
const ACTIONS = {
  pdf_download: 'Скачал сводку PDF',
  search_news: 'Ассистент искал новости',
  get_important_news: 'Ассистент смотрел важные новости',
  get_news_article: 'Ассистент открыл новость',
};
const REQUESTS = {
  'GET /api/news': 'Список новостей',
  'GET /api/news/{id}': 'Открыл новость',
  'GET /api/news/{id}/original': 'Открыл оригинал новости',
  'GET /api/news/overview': 'Главная: важное',
  'GET /api/news/map': 'Карта новостей',
  'GET /api/news/digest': 'Сводка за период',
  'GET /api/topics': 'Темы',
  'GET /api/search': 'Поиск по смыслу',
  'GET /api/sources': 'Источники',
  'PUT /api/sources/{id}/hidden': 'Скрыл источник',
  'DELETE /api/sources/{id}/hidden': 'Вернул источник',
  'GET /api/stats': 'Состояние системы',
  'GET /api/queries': 'Запросы жителей',
  'GET /api/queries/moods': 'Настроения жителей',
  'GET /api/queries/{id}': 'Открыл запрос жителей',
  'PUT /api/queries/{id}/decision': 'Разметил запрос жителей',
  'GET /api/queries/stoplist': 'Слова-фильтры',
  'POST /api/queries/stoplist': 'Добавил слово-фильтр',
  'DELETE /api/queries/stoplist/{id}': 'Удалил слово-фильтр',
  'POST /api/assistant/chat': 'Вопрос ассистенту',
  'POST /api/auth/login': 'Вход',
  'POST /api/auth/register': 'Регистрация',
  'GET /api/focus': 'Кабинет: задача',
  'PUT /api/focus': 'Сохранил задачу',
  'GET /api/tokens': 'Ключи подключения',
  'POST /api/tokens': 'Создал ключ подключения',
  'DELETE /api/tokens/{id}': 'Удалил ключ подключения',
  'GET /api/admin/overview': 'Аналитика',
  'GET /api/admin/users': 'Аналитика: пользователи',
  'GET /api/admin/events': 'Аналитика: журнал',
};
const STATUS = { 401: 'Не вошёл', 403: 'Нет доступа', 404: 'Не найдено', 429: 'Слишком часто' };
const DETAIL_LABELS = {
  q: 'слова', question: 'вопрос', id: 'номер', region: 'регион', email: 'почта', report: 'сводка',
  date_from: 'с', date_to: 'по', sphere: 'сфера', limit: 'сколько', article_ids: 'новости', article_id: 'новость',
};
// какая сводка скачана: период с главной или день из архива
const REPORTS = { today: 'за сегодня', yesterday: 'за вчера', week: 'за неделю' };
const detailValue = (key, value) => {
  if (key === 'report') return REPORTS[value] ?? value;
  if (Array.isArray(value)) return value.join(', ');
  return typeof value === 'object' && value !== null ? JSON.stringify(value) : value;
};
const METRICS = [
  { key: 'active_users', label: 'Пользователи', unit: ['пользователь', 'пользователя', 'пользователей'] },
  { key: 'visitors', label: 'Посетители', unit: ['посетитель', 'посетителя', 'посетителей'] },
  { key: 'page_views', label: 'Страницы', unit: ['страница', 'страницы', 'страниц'] },
  { key: 'questions', label: 'Вопросы', unit: ['вопрос', 'вопроса', 'вопросов'] },
];

const requestLabel = (name) => REQUESTS[name] ?? name;
const clientLabel = (name) => CLIENTS[name] ?? name;
const pageLabel = (name) => PAGES[name] ?? name;
const actionLabel = (name) => ACTIONS[name] ?? name;
const errorLabel = (name) => {
  const [code, ...rest] = name.split(' ');
  return `${requestLabel(rest.join(' '))}: ${STATUS[code] ?? `ошибка ${code}`}`;
};

function plural(value, [one, few, many]) {
  const n = Math.abs(value) % 100;
  if (n > 10 && n < 20) return many;
  if (n % 10 === 1) return one;
  if (n % 10 >= 2 && n % 10 <= 4) return few;
  return many;
}

// граница периода в часовом поясе администратора
function isoDay(date) {
  const pad = (n) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

function periodParams(days) {
  const to = new Date();
  const from = new Date();
  from.setDate(to.getDate() - days + 1);
  return { date_from: isoDay(from), date_to: isoDay(to), utc_offset: String(-to.getTimezoneOffset()) };
}

const query = (params) => new URLSearchParams(
  Object.entries(params).filter(([, value]) => value !== '' && value !== null && value !== undefined),
).toString();

const shortDate = (iso) => new Date(`${iso}T00:00:00`).toLocaleDateString('ru-RU', { day: 'numeric', month: 'long' });

export default function Admin() {
  const { user } = useAuth();
  // период и вкладка запоминаются: «Назад» из статьи возвращает на ту же вкладку
  const [days, setDays] = useRemembered('admin.days', 30);
  const [tab, setTab] = useRemembered('admin.tab', 'overview');
  // переход из списка пользователей в журнал одного пользователя
  const [userFilter, setUserFilter] = useRemembered('admin.user', '');
  // слова в подробностях записи: вопрос ассистенту, слова поиска
  const [textFilter, setTextFilter] = useRemembered('admin.text', '');
  const params = useMemo(() => periodParams(days), [days]);

  if (!user.is_admin) {
    return (
      <>
        <div className="page-head"><h1>Аналитика</h1></div>
        <div className="card"><p className="muted">Этот раздел только для администратора.</p></div>
      </>
    );
  }

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Аналитика</h1>
          <p>Кто и как пользуется системой: кабинет, Telegram-бот и ИИ-ассистенты.</p>
        </div>
        <div className="page-head-side">
          <div className="segmented admin-period" role="group" aria-label="Период">
            {PERIODS.map((item) => (
              <button key={item.days} type="button" aria-pressed={days === item.days} onClick={() => setDays(item.days)}>
                {item.label}
              </button>
            ))}
          </div>
        </div>
      </div>

      <div className="segmented admin-tabs" role="group" aria-label="Раздел аналитики">
        {TABS.map((item) => (
          <button key={item.id} type="button" aria-pressed={tab === item.id} onClick={() => setTab(item.id)}>
            {item.label}
          </button>
        ))}
      </div>

      {tab === 'overview' && (
        <Overview params={params} onSearch={(word) => { setTextFilter(word); setUserFilter(''); setTab('events'); }} />
      )}
      {tab === 'users' && (
        <Users params={params} onJournal={(id) => { setUserFilter(String(id)); setTab('events'); }} />
      )}
      {tab === 'events' && (
        <Journal params={params} userFilter={userFilter} onUserFilter={setUserFilter}
                 textFilter={textFilter} onTextFilter={setTextFilter} />
      )}
    </>
  );
}

// version – номер загрузки: после удаления записей данные загружаются заново
function useLoad(path, params, version = 0) {
  const [state, setState] = useState({ data: null, error: null });
  const key = `${path}?${query(params)}`;
  useEffect(() => {
    let alive = true;
    setState((current) => ({ data: current.data, error: null }));
    api(key)
      .then((data) => alive && setState({ data, error: null }))
      .catch((error) => alive && setState({ data: null, error }));
    return () => { alive = false; };
  }, [key, version]);
  return state;
}

// Удалить записи журнала: одну по номеру или все по отбору. Спрашивает подтверждение, сообщает итог
async function removeEvents(notify, { id, filters, count }) {
  const question = id
    ? 'Удалить эту запись журнала? Вернуть ее будет нельзя.'
    : `Удалить найденные записи журнала: ${formatNumber(count)}? Вернуть их будет нельзя.`;
  if (!window.confirm(question)) return false;
  try {
    if (id) {
      await api(`/admin/events/${id}`, { method: 'DELETE' });
      notify('Запись журнала удалена.');
    } else {
      const result = await api(`/admin/events?${query(filters)}`, { method: 'DELETE' });
      notify(`Удалено записей журнала: ${formatNumber(result.deleted)}.`);
    }
    return true;
  } catch (error) {
    notify(error.message);
    return false;
  }
}

function Overview({ params, onSearch }) {
  const { notify } = useApp();
  const [version, setVersion] = useState(0);
  const { data, error } = useLoad('/admin/overview', params, version);
  if (error) return <div className="form-error" role="alert">{error.message}</div>;
  if (!data) return <p className="muted">Загружаем…</p>;
  const t = data.totals;
  const tiles = [
    { label: 'Пользователей', value: t.users_total, hint: t.users_new ? `новых за период: ${formatNumber(t.users_new)}` : 'новых за период нет' },
    { label: 'Заходили', value: t.active_users, hint: 'пользователей за период' },
    { label: 'Посетители кабинета', value: t.visitors, hint: 'вместе с теми, кто не входил' },
    { label: 'Открыто страниц', value: t.page_views, hint: 'в кабинете' },
    { label: 'Вопросов ассистенту', value: t.questions, hint: 'в кабинете и боте' },
    { label: 'Поисков', value: t.searches, hint: 'по словам и по смыслу' },
    { label: 'Скачано сводок', value: t.downloads, hint: 'PDF' },
    { label: 'Сбоев сервера', value: t.errors, hint: t.errors ? 'подробности в журнале' : 'не было' },
  ];

  return (
    <>
      <div className="stats admin-stats">
        {tiles.map((tile) => (
          <div className="stat" key={tile.label}>
            <div>
              <div className="stat-label">{tile.label}</div>
              <div className="stat-value">{formatNumber(tile.value)}</div>
              <div className="stat-hint">{tile.hint}</div>
            </div>
          </div>
        ))}
      </div>

      <DayChart days={data.days} />

      <div className="admin-grid">
        <TopList title="Откуда заходят" items={data.clients} label={clientLabel} />
        <TopList title="Какие страницы открывают" items={data.pages} label={pageLabel} />
        <TopList title="Что ищут" items={data.searches} label={(name) => name} onSelect={onSearch}
                 hint="Нажмите на слова, чтобы открыть эти записи в журнале и при необходимости удалить" />
        <TopList title="Что делают" items={data.actions} label={actionLabel} />
        <TopList title="Частые обращения" items={data.requests} label={requestLabel} />
        <TopList title="Ошибки" items={data.errors} label={errorLabel} empty="Ошибок не было" />
      </div>

      <Questions
        items={data.questions}
        onDelete={async (id) => { if (await removeEvents(notify, { id })) setVersion((n) => n + 1); }}
      />
    </>
  );
}

// столбцы по дням: одна величина на выбор, подсказка при наведении
function DayChart({ days }) {
  const [metric, setMetric] = useState(METRICS[0]);
  const [hover, setHover] = useState(null);
  const values = days.map((day) => day[metric.key]);
  const top = niceMax(Math.max(0, ...values));
  const ticks = [...new Set([0, top / 2, top].filter(Number.isInteger))];
  const total = values.reduce((sum, value) => sum + value, 0);
  const point = hover === null ? null : days[hover];
  const labels = [0, Math.floor((days.length - 1) / 2), days.length - 1];

  return (
    <section className="card admin-chart" aria-labelledby="chart-title">
      <div className="admin-chart-head">
        <h2 id="chart-title" className="h-small">По дням</h2>
        <div className="segmented wrap" role="group" aria-label="Что показать">
          {METRICS.map((item) => (
            <button key={item.key} type="button" aria-pressed={metric.key === item.key} onClick={() => setMetric(item)}>
              {item.label}
            </button>
          ))}
        </div>
      </div>
      <div
        className="day-chart"
        role="img"
        aria-label={`${metric.label} по дням: всего ${formatNumber(total)}`}
        onMouseLeave={() => setHover(null)}
      >
        <div className="day-chart-axis" aria-hidden="true">
          {ticks.map((tick) => (
            <div className="day-chart-line" key={tick} style={{ bottom: `${(tick / top) * 100}%` }}>
              <span>{formatNumber(tick)}</span>
            </div>
          ))}
        </div>
        <div className={days.length > 45 ? 'day-chart-bars dense' : 'day-chart-bars'}>
          {days.map((day, index) => (
            <div
              className={hover === index ? 'day-col active' : 'day-col'}
              key={day.date}
              onMouseEnter={() => setHover(index)}
              onClick={() => setHover(index)}
            >
              <div className="day-bar" style={{ height: `${(day[metric.key] / top) * 100}%` }} />
            </div>
          ))}
        </div>
        {point && (
          <div
            className="day-tip"
            style={{ left: `${((hover + 0.5) / days.length) * 100}%` }}
            data-side={hover > days.length / 2 ? 'left' : 'right'}
          >
            <div className="muted">{shortDate(point.date)}</div>
            <strong>{formatNumber(point[metric.key])}</strong> {plural(point[metric.key], metric.unit)}
          </div>
        )}
      </div>
      <div className="day-chart-dates" aria-hidden="true">
        {[...new Set(labels)].map((index) => <span key={index}>{shortDate(days[index].date)}</span>)}
      </div>
    </section>
  );
}

function niceMax(value) {
  if (value <= 1) return 1;
  const power = 10 ** Math.floor(Math.log10(value));
  const step = [1, 2, 5, 10].find((n) => n * power >= value);
  return step * power;
}

// onSelect – строки можно нажать (слова поиска открывают журнал с этими словами)
function TopList({ title, items, label, empty = 'Пока нет данных', onSelect, hint }) {
  const max = Math.max(1, ...items.map((item) => item.count));
  return (
    <section className="card top-list">
      <h2 className="h-small">{title}</h2>
      {hint && items.length > 0 && <p className="small muted top-hint">{hint}</p>}
      {items.length === 0 && <p className="muted">{empty}</p>}
      <ol>
        {items.map((item) => {
          const row = (
            <>
              <div className="top-row">
                <span className="top-name">{label(item.name)}</span>
                <span className="top-count">
                  {formatNumber(item.count)}
                  {item.users > 0 && <span className="muted"> · {item.users} чел.</span>}
                </span>
              </div>
              <div className="top-bar"><div style={{ width: `${(item.count / max) * 100}%` }} /></div>
            </>
          );
          return (
            <li key={item.name}>
              {onSelect
                ? <button type="button" className="top-select" onClick={() => onSelect(item.name)}>{row}</button>
                : row}
            </li>
          );
        })}
      </ol>
    </section>
  );
}

function Questions({ items, onDelete }) {
  const [all, setAll] = useState(false);
  const shown = all ? items : items.slice(0, QUESTIONS_SHOWN);
  return (
    <section className="card" aria-labelledby="questions-title">
      <h2 id="questions-title" className="h-small">Последние вопросы ассистенту</h2>
      {items.length === 0 && <p className="muted">Вопросов пока не было</p>}
      <ul className="admin-questions">
        {shown.map((item) => (
          <li key={item.id}>
            <div className="question-head">
              <span className="muted">
                {formatDateTime(item.created_at)} · {item.email ?? 'без входа'} · {clientLabel(item.client)}
              </span>
              <button type="button" className="icon-btn danger-icon" aria-label="Удалить вопрос из журнала"
                      title="Удалить из журнала" onClick={() => onDelete(item.id)}>
                <Icon name="trash" />
              </button>
            </div>
            <div>{item.question}</div>
          </li>
        ))}
      </ul>
      {items.length > QUESTIONS_SHOWN && (
        <button className="btn more-btn" type="button" onClick={() => setAll(!all)}>
          {all ? 'Свернуть' : `Показать все (${items.length})`}
        </button>
      )}
    </section>
  );
}

function Users({ params, onJournal }) {
  const { data, error } = useLoad('/admin/users', params);
  if (error) return <div className="form-error" role="alert">{error.message}</div>;
  if (!data) return <p className="muted">Загружаем…</p>;
  return (
    <div className="table-wrap">
      <table className="table admin-table">
        <thead>
          <tr>
            <th>Пользователь</th>
            <th>Регион</th>
            <th>Был последний раз</th>
            <th>Действий</th>
            <th>Вопросов</th>
            <th>Поисков</th>
            <th>Откуда</th>
            <th><span className="visually-hidden">Журнал</span></th>
          </tr>
        </thead>
        <tbody>
          {data.map((row) => (
            <tr key={row.id}>
              <td>
                <div className="admin-email">{row.email}</div>
                <div className="stat-hint">с {formatDateTime(row.created_at)}</div>
              </td>
              <td data-label="Регион">{row.region?.name ?? 'не указан'}</td>
              <td data-label="Был последний раз">{formatDateTime(row.last_seen) ?? 'не заходил'}</td>
              <td data-label="Действий">{formatNumber(row.events)}</td>
              <td data-label="Вопросов">{formatNumber(row.questions)}</td>
              <td data-label="Поисков">{formatNumber(row.searches)}</td>
              <td data-label="Откуда">{row.clients.map(clientLabel).join(', ') || 'не заходил'}</td>
              <td className="cell-actions">
                <button className="btn" type="button" onClick={() => onJournal(row.id)} disabled={!row.events}>
                  Журнал
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Journal({ params, userFilter, onUserFilter, textFilter, onTextFilter }) {
  const { notify } = useApp();
  const users = useLoad('/admin/users', params).data ?? [];
  const [client, setClient] = useRemembered('admin.client', '');
  const [kind, setKind] = useRemembered('admin.kind', '');
  const [errors, setErrors] = useRemembered('admin.errors', false);
  const [pages, setPages] = useState(1);
  const [draft, setDraft] = useState(textFilter);
  const [version, setVersion] = useState(0);
  const selection = { ...params, user_id: userFilter, client, kind, text: textFilter, errors: errors ? 'true' : '' };
  const { data, error } = useLoad('/admin/events', { ...selection, limit: PAGE_SIZE * pages }, version);
  // удалить найденные можно, только если что-то выбрано: иначе это весь журнал за период
  const narrowed = Boolean(userFilter || client || kind || textFilter || errors);

  // при новом отборе снова с начала
  useEffect(() => setPages(1), [userFilter, client, kind, errors, textFilter, params]);
  useEffect(() => setDraft(textFilter), [textFilter]);
  useEffect(() => {
    const timer = setTimeout(() => { if (draft.trim() !== textFilter) onTextFilter(draft.trim()); }, TYPING_PAUSE);
    return () => clearTimeout(timer);
  }, [draft]);

  async function remove(target) {
    if (await removeEvents(notify, target)) setVersion((n) => n + 1);
  }

  return (
    <>
      <div className="card admin-filters">
        <div className="field">
          <label htmlFor="journal-user">Пользователь</label>
          <select id="journal-user" value={userFilter} onChange={(e) => onUserFilter(e.target.value)}>
            <option value="">Все</option>
            {users.map((row) => <option key={row.id} value={row.id}>{row.email}</option>)}
          </select>
        </div>
        <div className="field">
          <label htmlFor="journal-client">Откуда</label>
          <select id="journal-client" value={client} onChange={(e) => setClient(e.target.value)}>
            <option value="">Отовсюду</option>
            {Object.entries(CLIENTS).map(([value, text]) => <option key={value} value={value}>{text}</option>)}
          </select>
        </div>
        <div className="field">
          <label htmlFor="journal-kind">Что</label>
          <select id="journal-kind" value={kind} onChange={(e) => setKind(e.target.value)}>
            <option value="">Всё</option>
            {Object.entries(KINDS).map(([value, text]) => <option key={value} value={value}>{text}</option>)}
          </select>
        </div>
        <div className="field">
          <label htmlFor="journal-text">Слова</label>
          <input id="journal-text" type="search" value={draft} placeholder="В вопросе или поиске"
                 onChange={(e) => setDraft(e.target.value)} maxLength={200} />
        </div>
        <label className="check admin-errors">
          <input type="checkbox" checked={errors} onChange={(e) => setErrors(e.target.checked)} />
          Только ошибки
        </label>
      </div>

      {error && <div className="form-error" role="alert">{error.message}</div>}
      {!data && !error && <p className="muted">Загружаем…</p>}
      {data && (
        <>
          <div className="journal-head">
            <p className="found muted">Найдено записей: {formatNumber(data.total)}</p>
            {narrowed && data.total > 0 && (
              <button type="button" className="btn btn-danger"
                      onClick={() => remove({ filters: selection, count: data.total })}>
                <Icon name="trash" /> Удалить найденные
              </button>
            )}
          </div>
          {data.items.length > 0 && (
            <div className="table-wrap">
              <table className="table admin-table">
                <thead>
                  <tr>
                    <th>Когда</th>
                    <th>Кто</th>
                    <th>Откуда</th>
                    <th>Что</th>
                    <th>Подробности</th>
                    <th>Итог</th>
                    <th><span className="visually-hidden">Удалить</span></th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((item) => <JournalRow key={item.id} item={item} onDelete={() => remove({ id: item.id })} />)}
                </tbody>
              </table>
            </div>
          )}
          {data.items.length < data.total && (
            <button className="btn more-btn" type="button" onClick={() => setPages(pages + 1)}>
              Показать ещё
            </button>
          )}
        </>
      )}
    </>
  );
}

function JournalRow({ item, onDelete }) {
  const what = {
    request: requestLabel(item.name),
    page: `Открыл: ${pageLabel(item.name)}`,
    action: actionLabel(item.name),
    tool: actionLabel(item.name),
  }[item.kind] ?? item.name;
  const details = Object.entries(item.details ?? {})
    .map(([key, value]) => `${DETAIL_LABELS[key] ?? key}: ${detailValue(key, value)}`)
    .join('; ');
  const failed = item.status >= 400;
  return (
    <tr>
      <td>{formatDateTime(item.created_at)}</td>
      <td data-label="Кто">
        <span className="admin-email">{item.email ?? 'без входа'}</span>
      </td>
      <td data-label="Откуда">{clientLabel(item.client)}</td>
      <td data-label="Что" title={item.name}>{what}</td>
      <td data-label="Подробности" className="admin-details" title={details}>{details || '–'}</td>
      <td data-label="Итог">
        <div>
          {item.status === null
            ? '–'
            : failed
              ? <span className="badge red">{STATUS[item.status] ?? `ошибка ${item.status}`}</span>
              : 'выполнено'}
          {item.duration_ms !== null && <div className="stat-hint">{formatNumber(item.duration_ms)} мс</div>}
        </div>
      </td>
      <td className="cell-actions">
        <button type="button" className="icon-btn danger-icon" aria-label="Удалить запись" title="Удалить запись"
                onClick={onDelete}>
          <Icon name="trash" />
        </button>
      </td>
    </tr>
  );
}

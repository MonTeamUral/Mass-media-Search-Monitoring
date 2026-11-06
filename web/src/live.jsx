// Новости и источники из backend вместо демонстрационных данных data.js.
// События приводятся к тому же виду, что и в data.js, поэтому экраны почти не меняются.
// Ленту и сводку для главной экраны запрашивают сами, с отбором на сервере (fetchNews, fetchOverview):
// статей собирается сотни в день, загружать их все в браузер нельзя.
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { api } from './api/client.js';

const MONTHS = ['января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря'];
// тот же формат даты, что в data.js: по нему работают периоды «Сегодня», «Вчера», «Неделя»
export const formatDate = (d) => `${d.getDate()} ${MONTHS[d.getMonth()]} ${d.getFullYear()}`;
export const formatTime = (d) => d.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' });

const KIND_LABELS = { html: 'Сайт', rss: 'RSS-лента', telegram: 'Telegram-канал' };

// надежность источника (sources.trust)
export const TRUST_LABELS = { official: 'Официальный', media: 'СМИ', other: 'Прочий' };

// из каких признаков сложился приоритет (ai-worker/app/priority.py)
export const FACTOR_LABELS = {
  government: 'решение властей или Банка России',
  macro: 'макроэкономические показатели',
  region: 'касается Свердловской области или Урала',
  scale: 'затрагивает отрасль или много людей',
  official: 'официальный источник',
  private: 'частная история или мелкое событие',
};

export function toEvent(item, industries = {}) {
  const published = new Date(item.published_at);
  const url = new URL(item.url);
  return {
    id: item.id,
    title: item.title,
    type: 'news',
    source: item.source,
    sourceId: item.source_id,
    url: item.url,
    link: url.host + url.pathname,
    date: formatDate(published),
    // для списков, где есть статьи разных дней: «5 нояб.»
    shortDate: published.toLocaleDateString('ru-RU', { day: 'numeric', month: 'short' }),
    time: formatTime(published),
    publishedAt: published,
    // приоритет и «почему важно» ставит ai-worker по признакам новости и надежности источника
    priority: item.priority || null,
    why: item.priority_reasons || [],
    factors: item.priority_factors || [],
    sourceTrust: item.source_trust,
    // сверка выжимки со статьей: ok, issues или null, если еще не проверялась
    summaryCheck: item.summary_check || null,
    summaryIssues: item.summary_issues || [],
    topics: (item.industry_codes || []).map((code) => industries[code] || code),
    industryCodes: item.industry_codes || [],
    summary: item.summary || item.excerpt,
    // картинка статьи на сайте источника или null
    image: item.image_url || null,
    hasSummary: Boolean(item.summary),
    status: item.status,
    similarity: item.similarity,
  };
}

function toSource(item) {
  const polled = item.last_polled_at ? new Date(item.last_polled_at) : null;
  const today = formatDate(new Date());
  return {
    id: item.id,
    name: item.name,
    kind: KIND_LABELS[item.kind] || item.kind,
    ok: item.enabled,
    last: polled ? (formatDate(polled) === today ? formatTime(polled) : `${formatDate(polled)}, ${formatTime(polled)}`) : 'ещё не опрашивался',
    found: item.news_24h,
    total: item.news_total,
    trust: TRUST_LABELS[item.trust] || item.trust,
    summaryIssues: item.summary_issues,
  };
}

// день ГГГГ-ММ-ДД по часам пользователя и обратно
export const isoDate = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
export function fromIsoDate(value) {
  const [year, month, day] = value.split('-').map(Number);
  return new Date(year, month - 1, day);
}

// Отбор для /news и /news/overview. Дни сервер считает в часовом поясе пользователя (utc_offset),
// поэтому «сегодня» в кабинете и на сервере одно и то же.
function feedQuery({ from, to, sourceId, priority, q, topics = [], ...rest }) {
  const params = new URLSearchParams({ utc_offset: String(-new Date().getTimezoneOffset()) });
  if (from) params.set('date_from', isoDate(from));
  if (to) params.set('date_to', isoDate(to));
  if (sourceId) params.set('source_id', sourceId);
  if (priority) params.set('priority', priority);
  if (q && q.trim()) params.set('q', q.trim());
  topics.forEach((topic) => params.append('topics', topic));
  Object.entries(rest).forEach(([key, value]) => value !== undefined && params.set(key, String(value)));
  return params.toString();
}

// страница ленты (limit, offset) и сколько всего статей подходит под отбор
export async function fetchNews(filter, industries) {
  const page = await api(`/news?${feedQuery(filter)}`);
  return { events: page.items.map((item) => toEvent(item, industries)), total: page.total };
}

// сводка для главной: счетчики за период, ключевые события, тенденции недели и прошлые дни
export async function fetchOverview(filter, industries) {
  const data = await api(`/news/overview?${feedQuery(filter)}`);
  return {
    total: data.total,
    high: data.high,
    keyEvents: data.key_events.map((item) => toEvent(item, industries)),
    trends: data.trends,
    days: data.days.map((day) => ({ ...day, day: fromIsoDate(day.date) })),
  };
}

const LiveContext = createContext(null);
export const useLive = () => useContext(LiveContext);

export function LiveProvider({ children }) {
  // version растет при каждой загрузке: по нему экраны заново запрашивают свои новости
  const [state, setState] = useState({ sources: [], industries: {}, loading: true, error: null, loadedAt: null, version: 0 });

  const reload = useCallback(async () => {
    setState((current) => ({ ...current, loading: true }));
    try {
      const [sources, industries] = await Promise.all([api('/sources'), api('/industries')]);
      const names = Object.fromEntries(industries.map((item) => [item.code, item.name]));
      setState((current) => ({
        sources: sources.map(toSource),
        industries: names,
        loading: false,
        error: null,
        loadedAt: new Date(),
        version: current.version + 1,
      }));
    } catch (error) {
      // экраны все равно пробуют загрузить новости: без справочника отраслей вместо названий будут коды
      setState((current) => ({ ...current, loading: false, error: error.message, version: current.version + 1 }));
    }
  }, []);

  useEffect(() => { reload(); }, [reload]);

  const value = useMemo(() => ({ ...state, reload }), [state, reload]);
  return <LiveContext.Provider value={value}>{children}</LiveContext.Provider>;
}

// ТЕСТОВАЯ ВЕРСИЯ: настоящие новости и источники из backend вместо демонстрационных данных data.js.
// События приводятся к тому же виду, что и в data.js, поэтому экраны почти не меняются.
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

const LiveContext = createContext(null);
export const useLive = () => useContext(LiveContext);

export function LiveProvider({ children }) {
  const [state, setState] = useState({ events: [], sources: [], industries: {}, loading: true, error: null, loadedAt: null });

  const reload = useCallback(async () => {
    setState((current) => ({ ...current, loading: true }));
    try {
      const [news, sources, industries] = await Promise.all([api('/news'), api('/sources'), api('/industries')]);
      const names = Object.fromEntries(industries.map((item) => [item.code, item.name]));
      setState({
        events: news.map((item) => toEvent(item, names)),
        sources: sources.map(toSource),
        industries: names,
        loading: false,
        error: null,
        loadedAt: new Date(),
      });
    } catch (error) {
      setState((current) => ({ ...current, loading: false, error: error.message }));
    }
  }, []);

  useEffect(() => { reload(); }, [reload]);

  const value = useMemo(() => ({ ...state, reload }), [state, reload]);
  return <LiveContext.Provider value={value}>{children}</LiveContext.Provider>;
}

// Новости и источники из backend вместо демонстрационных данных data.js.
// События приводятся к тому же виду, что и в data.js, поэтому экраны почти не меняются.
// Ленту и сводку для главной экраны запрашивают сами, с отбором на сервере (fetchNews, fetchOverview):
// статей собирается сотни в день, загружать их все в браузер нельзя.
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { api, tokenStore } from './api/client.js';

// регион по умолчанию для приоритета «для меня», как в backend (settings.default_region)
export const DEFAULT_REGION = '66';

const MONTHS = ['января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря'];
// тот же формат даты, что в data.js: по нему работают периоды «Сегодня», «Вчера», «Неделя»
export const formatDate = (d) => `${d.getDate()} ${MONTHS[d.getMonth()]} ${d.getFullYear()}`;
export const formatTime = (d) => d.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' });

const KIND_LABELS = { html: 'Сайт', rss: 'RSS-лента', telegram: 'Telegram-канал' };

// надежность источника (sources.trust)
export const TRUST_LABELS = { official: 'Официальный', media: 'СМИ', other: 'Прочий' };

// как идет сбор у источника (backend, /api/sources)
export const SOURCE_STATE_LABELS = {
  ok: 'Работает',
  late: 'Задерживается',
  waiting: 'Еще не опрашивался',
  disabled: 'Отключен администратором',
};

// из чего сложился приоритет (ai-worker/app/priority.py)
export const FACTOR_LABELS = {
  authority_federal: 'решение федеральных властей или Банка России',
  authority_regional: 'решение властей региона',
  authority_municipal: 'решение властей города',
  reach_country: 'касается всей страны или отрасли',
  reach_region: 'касается всего региона',
  reach_city: 'касается жителей города',
  impact_direct: 'прямые последствия для людей',
  impact_indirect: 'возможны последствия для людей',
  // признаки разметки до версии 4
  economy_direct: 'прямые последствия для людей',
  economy_indirect: 'возможны последствия для людей',
  figures: 'официальные показатели',
  official: 'официальный источник',
  coverage: 'о событии написали несколько изданий',
  estimated: 'оценено по похожим статьям: модель эту статью не разметила',
  abroad_only: 'за рубежом, Россию не касается',
  abroad_affects_russia: 'за рубежом, влияет на Россию',
  trivia: 'мелкое событие',
};

// полосы балла 1–10: цвет значка и прежние «высокий/средний/низкий»
export const scoreBand = (score) => (score >= 7 ? 'high' : score >= 4 ? 'medium' : 'low');

// статья в блоке «По вашей задаче» – от этой близости к задаче (backend, TASK_BLOCK_MIN)
export const TASK_MATCH_MIN = 0.6;

// почему статья важна именно вам: коротко для значка
export function forYouReason(event) {
  if (event.taskMatch !== null && event.taskMatch >= TASK_MATCH_MIN) return 'по задаче';
  if (event.taskMatch !== null && event.taskMatch >= 0.3) return 'близко к задаче';
  if (event.myRegion) return 'ваш регион';
  if (event.mySphere) return 'ваша сфера';
  return '';
}

export function toEvent(item, industries = {}) {
  const published = new Date(item.published_at);
  const url = new URL(item.url);
  const topicRefs = item.topics || [];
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
    // важность 1–10 ставит ai-worker: для страны и для регионов статьи, одна для всех
    score: item.priority_score ?? null,
    localScore: item.priority_score_local ?? null,
    // резонанс: сколько разных изданий написали о том же событии
    coverage: item.coverage ?? 1,
    estimated: Boolean(item.priority_estimated),
    // решение властей, которое модель нашла в статье: на нем держится признак «решение властей»
    decision: item.priority_decision || '',
    // для вас 1–10 считает backend: близость к задаче, свой регион и своя сфера с поправкой на важность
    myScore: item.my_priority_score ?? item.priority_score ?? null,
    taskMatch: item.my_task_match ?? null,
    myRegion: Boolean(item.my_region),
    mySphere: Boolean(item.my_sphere),
    priority: item.priority || null,
    why: item.priority_reasons || [],
    factors: item.priority_factors || [],
    regions: item.regions || [],
    abroad: item.abroad || null,
    sourceTrust: item.source_trust,
    // сверка выжимки со статьей: ok, issues или null, если еще не проверялась
    summaryCheck: item.summary_check || null,
    summaryIssues: item.summary_issues || [],
    // темы выделяет система; отрасли – из справочника
    topics: topicRefs.map((topic) => topic.name),
    topicRefs,
    industries: (item.industry_codes || []).map((code) => industries[code] || code),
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
    state: item.state,
    hidden: item.hidden,
    region: item.region,
    polledAt: polled,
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

// Отбор для /news, /news/overview и /topics. Дни сервер считает в часовом поясе пользователя (utc_offset),
// поэтому «сегодня» в кабинете и на сервере одно и то же.
function feedQuery({
  from, to, sourceId, priority, q, topics = [], regions = [], minScore, scoreKind, abroad, topicIds = [],
  industries = [], sourceIds = [], sourceScope, since, ...rest
}) {
  const params = new URLSearchParams({ utc_offset: String(-new Date().getTimezoneOffset()) });
  if (from) params.set('date_from', isoDate(from));
  if (to) params.set('date_to', isoDate(to));
  if (sourceId) params.set('source_id', sourceId);
  if (priority) params.set('priority', priority);
  if (q && q.trim()) params.set('q', q.trim());
  topics.forEach((topic) => params.append('topics', topic));
  regions.forEach((code) => params.append('region', code));
  if (minScore) params.set('min_score', String(minScore));
  if (scoreKind && scoreKind !== 'mine') params.set('score', scoreKind);
  if (abroad && abroad !== 'all') params.set('abroad', abroad);
  topicIds.forEach((id) => params.append('topic', String(id)));
  industries.forEach((code) => params.append('industry', code));
  sourceIds.forEach((id) => params.append('source', String(id)));
  if (sourceScope) params.set('source_scope', sourceScope);
  if (since) params.set('since', since.toISOString());
  Object.entries(rest).forEach(([key, value]) => value !== undefined && params.set(key, String(value)));
  return params.toString();
}

// страница ленты (limit, offset) и сколько всего статей подходит под отбор
export async function fetchNews(filter, industries) {
  const page = await api(`/news?${feedQuery(filter)}`);
  return { events: page.items.map((item) => toEvent(item, industries)), total: page.total };
}

// сводка для главной: счетчики, статьи по моей задаче, ключевые события, главное в моем регионе и по стране,
// тенденции и прошлые дни
export async function fetchOverview(filter, industries) {
  const data = await api(`/news/overview?${feedQuery(filter)}`);
  const events = (items) => items.map((item) => toEvent(item, industries));
  return {
    total: data.total,
    high: data.high,
    important: data.important ?? 0,
    region: data.region,
    task: data.task,
    taskEvents: events(data.task_events),
    keyEvents: events(data.key_events),
    regionEvents: events(data.region_events),
    countryEvents: events(data.country_events),
    trends: data.trends,
    // false – прошлую неделю не сравнить, trends – самые частые темы недели
    trendsComparable: data.trends_comparable ?? false,
    days: data.days.map((day) => ({ ...day, day: fromIsoDate(day.date) })),
  };
}

// статьи периода с регионами для карты на главной: самые важные первыми
export async function fetchMap(filter) {
  const data = await api(`/news/map?${feedQuery(filter)}`);
  return { items: data.items, withRegions: data.with_regions, withoutRegion: data.without_region };
}

// самые частые темы за период: [{id, name, count}]
export const fetchTopics = (filter) => api(`/topics?${feedQuery(filter)}`);

// аналитическая сводка за период: выводы модели со ссылками на статьи (backend держит ее в кэше до получаса)
export async function fetchDigest(filter) {
  const data = await api(`/news/digest?${feedQuery(filter)}`);
  const byNumber = Object.fromEntries(data.articles.map((article) => [article.n, article]));
  // ссылка пункта – номер статьи; рядом с ним нужны id и заголовок статьи
  const points = (list) => list.map((point) => ({ text: point.text, refs: point.refs.map((n) => byNumber[n]).filter(Boolean) }));
  return {
    available: data.available,
    // почему выводов нет, если причина известна: например, исчерпан дневной лимит ИИ
    note: data.note ?? null,
    generatedAt: new Date(data.generated_at),
    region: data.region,
    task: data.task,
    articles: data.articles,
    sections: [
      { id: 'main', title: 'Главное', points: points(data.main) },
      { id: 'task', title: 'Для вашей задачи', points: points(data.task_points) },
      { id: 'region', title: data.region ? `Для региона: ${data.region.name}` : 'Для региона', points: points(data.region_points) },
      { id: 'trends', title: 'Тенденции', points: points(data.trends) },
      { id: 'watch', title: 'На что обратить внимание', points: points(data.watch) },
    ].filter((section) => section.points.length),
  };
}

const LiveContext = createContext(null);
export const useLive = () => useContext(LiveContext);

export function LiveProvider({ children }) {
  // version растет при каждой загрузке: по нему экраны заново запрашивают свои новости
  const [state, setState] = useState({
    sources: [], industries: {}, regions: [], myRegion: DEFAULT_REGION, loading: true, error: null, updatedAt: null,
    version: 0,
  });

  const reload = useCallback(async () => {
    setState((current) => ({ ...current, loading: true }));
    try {
      // мой регион – из фокуса пользователя; без входа или без выбора – регион по умолчанию
      const focus = tokenStore.get() ? api('/focus').catch(() => null) : Promise.resolve(null);
      const [sources, industries, regions, myFocus] = await Promise.all([
        api('/sources'), api('/industries'), api('/regions'), focus,
      ]);
      const names = Object.fromEntries(industries.map((item) => [item.code, item.name]));
      const mapped = sources.map(toSource);
      // данные обновлены, когда система последний раз собирала новости, а не когда открыли страницу
      const updatedAt = mapped.reduce(
        (latest, source) => (source.polledAt && (!latest || source.polledAt > latest) ? source.polledAt : latest), null,
      );
      setState((current) => ({
        sources: mapped,
        industries: names,
        regions,
        myRegion: myFocus?.region_code || DEFAULT_REGION,
        loading: false,
        error: null,
        updatedAt,
        version: current.version + 1,
      }));
      return updatedAt;
    } catch (error) {
      // экраны все равно пробуют загрузить новости: без справочника отраслей вместо названий будут коды
      setState((current) => ({ ...current, loading: false, error: error.message, version: current.version + 1 }));
      return null;
    }
  }, []);

  useEffect(() => { reload(); }, [reload]);

  // название региона по коду: «66» → «Свердловская область»
  const regionNames = useMemo(() => Object.fromEntries(state.regions.map((item) => [item.code, item.name])), [state.regions]);
  const value = useMemo(() => ({ ...state, regionNames, reload }), [state, regionNames, reload]);
  return <LiveContext.Provider value={value}>{children}</LiveContext.Provider>;
}

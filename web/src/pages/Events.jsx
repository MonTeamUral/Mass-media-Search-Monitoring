import { useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { fetchNews, fetchTopics, useLive } from '../live.jsx';
import EventList from '../components/EventList.jsx';
import Icon from '../components/Icon.jsx';
import RegionPicker from '../components/RegionPicker.jsx';

const PAGE_SIZE = 50;
// слова уходят в поиск, когда пользователь перестал печатать
const TYPING_PAUSE = 400;
const TOPICS_LIMIT = 40;

// периоды: сколько дней назад начинается (null – за все время)
const PERIODS = [
  { id: '', label: 'Все время', days: null },
  { id: 'today', label: 'Сегодня', days: 0 },
  { id: 'week', label: '7 дней', days: 6 },
  { id: 'month', label: '30 дней', days: 29 },
];
const SCORES = [
  { id: '', label: 'Любой' },
  { id: '4', label: 'от 4' },
  { id: '7', label: 'от 7' },
];
const ABROAD = [
  { id: '', label: 'Все статьи' },
  { id: 'exclude', label: 'Без зарубежья' },
  { id: 'only', label: 'Только зарубежье' },
];
const SOURCE_SCOPES = [
  { id: '', label: 'Все источники' },
  { id: 'federal', label: 'Всероссийские' },
  { id: 'regional', label: 'Региональные' },
];

function daysAgo(n) {
  const day = new Date();
  day.setDate(day.getDate() - n);
  return day;
}

// Отбор хранится в адресе страницы (/events?region=66&min=7): работает «Назад», ссылкой можно поделиться,
// главная ведет сюда с готовым отбором
function readFilter(params) {
  return {
    q: params.get('q') || '',
    period: params.get('period') || '',
    min: params.get('min') || '',
    general: params.get('score') === 'general',
    regions: params.getAll('region'),
    abroad: params.get('abroad') || '',
    topics: params.getAll('topic').map(Number).filter(Boolean),
    industries: params.getAll('industry'),
    sources: params.getAll('source').map(Number).filter(Boolean),
    scope: params.get('scope') || '',
  };
}

function writeFilter(filter) {
  const params = new URLSearchParams();
  if (filter.q) params.set('q', filter.q);
  if (filter.period) params.set('period', filter.period);
  if (filter.min) params.set('min', filter.min);
  if (filter.general) params.set('score', 'general');
  filter.regions.forEach((code) => params.append('region', code));
  if (filter.abroad) params.set('abroad', filter.abroad);
  filter.topics.forEach((id) => params.append('topic', String(id)));
  filter.industries.forEach((code) => params.append('industry', code));
  filter.sources.forEach((id) => params.append('source', String(id)));
  if (filter.scope) params.set('scope', filter.scope);
  return params;
}

// отбор для backend (live.jsx, feedQuery)
function toQuery(filter, words) {
  const period = PERIODS.find((item) => item.id === filter.period);
  return {
    q: words,
    from: period && period.days !== null ? daysAgo(period.days) : undefined,
    to: period && period.days !== null ? daysAgo(0) : undefined,
    minScore: filter.min ? Number(filter.min) : undefined,
    scoreKind: filter.general ? 'general' : 'mine',
    regions: filter.regions,
    abroad: filter.abroad || undefined,
    topicIds: filter.topics,
    industries: filter.industries,
    sourceIds: filter.sources,
    sourceScope: filter.scope || undefined,
  };
}

export default function Events() {
  const [params, setParams] = useSearchParams();
  const filter = useMemo(() => readFilter(params), [params]);
  const live = useLive();
  const [query, setQuery] = useState(filter.q);
  const [words, setWords] = useState(filter.q);
  // на телефоне фильтры открываются поверх страницы
  const [panelOpen, setPanelOpen] = useState(false);
  const [topicSearch, setTopicSearch] = useState('');
  // Отбирает сервер, сюда приходят страницы по PAGE_SIZE статей. total – сколько всего подходит под отбор
  const [feed, setFeed] = useState({ events: [], total: 0, loading: true, error: null });
  // частые темы под текущий отбор: из них выбираются темы
  const [topics, setTopics] = useState([]);
  // номер последнего запроса: ответ на устаревший запрос (отбор успел смениться) не показывается
  const request = useRef(0);

  function update(changes) {
    setParams(writeFilter({ ...filter, ...changes }), { replace: true });
  }

  useEffect(() => {
    const timer = setTimeout(() => {
      setWords(query);
      if (query !== filter.q) update({ q: query });
    }, TYPING_PAUSE);
    return () => clearTimeout(timer);
  }, [query]);

  const backendFilter = useMemo(() => toQuery(filter, words), [filter, words]);

  async function load(offset) {
    const id = ++request.current;
    setFeed((current) => ({ ...current, loading: true }));
    try {
      const page = await fetchNews({ ...backendFilter, limit: PAGE_SIZE, offset }, live.industries);
      if (id !== request.current) return;
      setFeed((current) => ({
        events: offset ? [...current.events, ...page.events] : page.events,
        total: page.total,
        loading: false,
        error: null,
      }));
    } catch (error) {
      if (id === request.current) setFeed((current) => ({ ...current, loading: false, error: error.message }));
    }
  }

  useEffect(() => {
    if (live.version) load(0);
  }, [backendFilter, live.version, live.industries]);

  useEffect(() => {
    if (!live.version) return undefined;
    let cancelled = false;
    // темы считаются без отбора по самим темам: иначе в списке остались бы только выбранные
    fetchTopics({ ...backendFilter, topicIds: [], limit: TOPICS_LIMIT })
      .then((items) => !cancelled && setTopics(items))
      .catch(() => !cancelled && setTopics([]));
    return () => { cancelled = true; };
  }, [backendFilter, live.version]);

  const { events } = feed;
  const emptyText = feed.loading
    ? 'Загружаем новости...'
    : feed.error && `Не удалось загрузить новости: ${feed.error}`;

  const activeFilters = [filter.period, filter.min, filter.abroad, filter.scope].filter(Boolean).length
    + filter.regions.length + filter.topics.length + filter.industries.length + filter.sources.length;

  function reset() {
    setQuery('');
    setWords('');
    setParams(new URLSearchParams(), { replace: true });
  }

  const toggle = (key, value) => update({
    [key]: filter[key].includes(value) ? filter[key].filter((item) => item !== value) : [...filter[key], value],
  });

  // названия выбранного для строки «Выбрано»: темы могут не попасть в частые, тогда показывается номер
  const topicNames = Object.fromEntries(topics.map((topic) => [topic.id, topic.name]));
  const sourceNames = Object.fromEntries(live.sources.map((source) => [source.id, source.name]));
  const chosen = [
    ...filter.regions.map((code) => ({ key: 'regions', value: code, label: live.regionNames[code] || code })),
    ...filter.topics.map((id) => ({ key: 'topics', value: id, label: topicNames[id] || `тема ${id}` })),
    ...filter.industries.map((code) => ({ key: 'industries', value: code, label: live.industries[code] || code })),
    ...filter.sources.map((id) => ({ key: 'sources', value: id, label: sourceNames[id] || `источник ${id}` })),
  ];
  const shownTopics = topics.filter((topic) => topic.name.includes(topicSearch.trim().toLowerCase()));

  return (
    <>
      <div className="page-head">
        <div>
          <h1>События</h1>
          <p>Все найденные сообщения. Выберите условия справа, и список сразу изменится.</p>
        </div>
      </div>

      <div className="events-search">
        <div className="search">
          <Icon name="search" />
          <input
            type="search"
            aria-label="Поиск по словам"
            placeholder="Поиск по словам, например: субсидии"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>
        <button className="btn filters-open" onClick={() => setPanelOpen(true)}>
          <Icon name="filter" /> Фильтры{activeFilters > 0 && ` (${activeFilters})`}
        </button>
      </div>

      {chosen.length > 0 && (
        <div className="tags chosen">
          <span className="muted">Выбрано:</span>
          {chosen.map((item) => (
            <button className="chip" aria-label={`Убрать: ${item.label}`} onClick={() => toggle(item.key, item.value)} key={`${item.key}-${item.value}`}>
              {item.label} <Icon name="close" />
            </button>
          ))}
        </div>
      )}

      <p className="muted found">
        Найдено сообщений: {feed.total.toLocaleString('ru-RU')}
        {events.length < feed.total && `, показаны первые ${events.length}`}
      </p>

      <div className="events-layout">
        <div>
          <EventList events={events} emptyText={emptyText || undefined} />
          {events.length > 0 && events.length < feed.total && (
            <button className="btn more-btn" disabled={feed.loading} onClick={() => load(events.length)}>
              {feed.loading ? 'Загружаем...' : `Показать еще ${Math.min(PAGE_SIZE, feed.total - events.length)}`}
            </button>
          )}
        </div>

        <aside className={panelOpen ? 'filter-panel open' : 'filter-panel'} aria-label="Фильтры">
          <div className="filter-head">
            <h2 className="h-small">Фильтры</h2>
            <button className="icon-btn filter-close" aria-label="Закрыть фильтры" onClick={() => setPanelOpen(false)}>
              <Icon name="close" />
            </button>
          </div>

          <div className="filter-body">
            <div className="field">
              <span className="filter-title">Период</span>
              <div className="segmented wrap" role="group" aria-label="Период">
                {PERIODS.map((item) => (
                  <button aria-pressed={filter.period === item.id} onClick={() => update({ period: item.id })} key={item.id || 'all'}>
                    {item.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="field">
              <span className="filter-title">Приоритет</span>
              <div className="segmented" role="group" aria-label="Приоритет">
                {SCORES.map((item) => (
                  <button aria-pressed={filter.min === item.id} onClick={() => update({ min: item.id })} key={item.id || 'any'}>
                    {item.label}
                  </button>
                ))}
              </div>
              <label className="check">
                <input type="checkbox" checked={filter.general} onChange={() => update({ general: !filter.general })} />
                По общему приоритету, без учета моего региона
              </label>
            </div>

            <div className="field">
              <span className="filter-title">Регион</span>
              <RegionPicker
                regions={live.regions}
                value={filter.regions}
                onChange={(regions) => update({ regions })}
                myRegion={live.myRegion}
              />
            </div>

            <div className="field">
              <label htmlFor="f-abroad">Зарубежье</label>
              <select id="f-abroad" value={filter.abroad} onChange={(e) => update({ abroad: e.target.value })}>
                {ABROAD.map((item) => <option value={item.id} key={item.id || 'all'}>{item.label}</option>)}
              </select>
            </div>

            <div className="field">
              <label htmlFor="f-scope">Источники</label>
              <select id="f-scope" value={filter.scope} onChange={(e) => update({ scope: e.target.value })}>
                {SOURCE_SCOPES.map((item) => <option value={item.id} key={item.id || 'all'}>{item.label}</option>)}
              </select>
              {live.sources.map((source) => (
                <label className={filter.sources.includes(source.id) ? 'check checked' : 'check'} key={source.id}>
                  <input type="checkbox" checked={filter.sources.includes(source.id)} onChange={() => toggle('sources', source.id)} />
                  {source.name}
                  <span className="small muted">{source.region ? source.region.name : 'всероссийский'}</span>
                </label>
              ))}
            </div>

            <div className="field">
              <span className="filter-title">Темы</span>
              <span className="field-hint">Темы выделяет система по текстам статей, первыми самые частые.</span>
              <div className="search">
                <Icon name="search" />
                <input
                  type="search"
                  aria-label="Поиск по темам"
                  placeholder="Поиск по темам..."
                  value={topicSearch}
                  onChange={(e) => setTopicSearch(e.target.value)}
                />
              </div>
              {shownTopics.length === 0 && <p className="muted">Тем пока нет.</p>}
              {shownTopics.map((topic) => (
                <label className={filter.topics.includes(topic.id) ? 'check checked' : 'check'} key={topic.id}>
                  <input type="checkbox" checked={filter.topics.includes(topic.id)} onChange={() => toggle('topics', topic.id)} />
                  {topic.name}
                  <span className="small muted">{topic.count}</span>
                </label>
              ))}
            </div>

            <div className="field">
              <span className="filter-title">Отрасли</span>
              {Object.entries(live.industries).map(([code, name]) => (
                <label className={filter.industries.includes(code) ? 'check checked' : 'check'} key={code}>
                  <input type="checkbox" checked={filter.industries.includes(code)} onChange={() => toggle('industries', code)} />
                  {name}
                </label>
              ))}
            </div>
          </div>

          <div className="filter-foot">
            <button className="btn" onClick={reset}>Сбросить всё</button>
            <button className="btn btn-primary filter-apply" onClick={() => setPanelOpen(false)}>
              Показать: {feed.total}
            </button>
          </div>
        </aside>
      </div>
    </>
  );
}

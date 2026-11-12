import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigationType, useSearchParams } from 'react-router-dom';
import { fetchNews, fetchTopics, useLive } from '../live.jsx';
import EventList from '../components/EventList.jsx';
import FilterDropdown, { Choice } from '../components/FilterDropdown.jsx';
import Icon from '../components/Icon.jsx';
import RegionPicker from '../components/RegionPicker.jsx';
import { cached, keep } from '../remember.js';

const PAGE_SIZE = 50;
// слова уходят в поиск, когда пользователь перестал печатать
const TYPING_PAUSE = 400;
const TOPICS_LIMIT = 40;

// Фильтры – строка кнопок над списком: у каждой маленькое окошко с простыми вариантами. Выбранное видно
// прямо на кнопке. Подписи – обычными словами: пользователь не обязан знать, что такое «балл 7».

// периоды: сколько дней назад начинается (null – за все время)
const PERIODS = [
  { id: '', label: 'За все время', days: null },
  { id: 'today', label: 'Сегодня', days: 0 },
  { id: 'week', label: 'За неделю', days: 6 },
  { id: 'month', label: 'За месяц', days: 29 },
];
const IMPORTANCE = [
  { id: '', label: 'Любые новости' },
  { id: '4', label: 'Средние и важные', hint: 'приоритет от 4 из 10' },
  { id: '7', label: 'Только важные', hint: 'приоритет от 7 из 10' },
];
const IMPORTANCE_FOR = [
  { id: '', label: 'Для вас', hint: 'по вашей задаче, региону и сфере' },
  { id: 'general', label: 'Важность события', hint: 'для страны, одна для всех' },
];
const ABROAD = [
  { id: '', label: 'Все новости' },
  { id: 'exclude', label: 'Без новостей о загранице' },
  { id: 'only', label: 'Только о загранице' },
];
const SOURCE_SCOPES = [
  { id: '', label: 'Все источники' },
  { id: 'federal', label: 'Всероссийские СМИ и ведомства' },
  { id: 'regional', label: 'Региональные СМИ' },
];
const SORTS = [
  { id: '', label: 'Сначала новые' },
  { id: 'mine', label: 'Сначала важные для вас' },
  { id: 'general', label: 'Сначала важные события' },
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
    // только статьи по задаче из кабинета: «Все» в блоке «По вашей задаче» на главной
    task: params.get('task') === '1',
    // прежняя ссылка «сначала важные» сортировала по тому же баллу, что и отбор
    sort: params.get('sort') === 'important' ? (params.get('score') === 'general' ? 'general' : 'mine') : params.get('sort') || '',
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
  if (filter.task) params.set('task', '1');
  if (filter.sort) params.set('sort', filter.sort);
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
    task: filter.task || undefined,
    sort: filter.sort || undefined,
  };
}

// «Челябинская область и еще 2»
const summary = (names) => (names.length > 1 ? `${names[0]} и еще ${names.length - 1}` : names[0] || '');
const labelOf = (options, id) => options.find((option) => option.id === id)?.label;

// флажки для выбора нескольких значений
function Checks({ items, value, onToggle }) {
  return (
    <div className="choice">
      {items.map((item) => (
        <label className={value.includes(item.id) ? 'choice-item checked' : 'choice-item'} key={item.id}>
          <input type="checkbox" checked={value.includes(item.id)} onChange={() => onToggle(item.id)} />
          <span>
            {item.label}
            {item.hint && <span className="small muted choice-hint">{item.hint}</span>}
          </span>
        </label>
      ))}
    </div>
  );
}

export default function Events() {
  const [params, setParams] = useSearchParams();
  const filter = useMemo(() => readFilter(params), [params]);
  const live = useLive();
  const [query, setQuery] = useState(filter.q);
  const [words, setWords] = useState(filter.q);
  const [topicSearch, setTopicSearch] = useState('');
  // Отбирает сервер, сюда приходят страницы по PAGE_SIZE статей. total – сколько всего подходит под отбор.
  // «Назад» из статьи показывает те же загруженные страницы, что были (cached), а не первые 50 заново
  const navigationType = useNavigationType();
  const cacheKey = `events?${params}`;
  const restored = useRef(navigationType === 'POP' ? cached(cacheKey) : null);
  const [feed, setFeed] = useState(restored.current
    ? { ...restored.current, loading: false, error: null }
    : { events: [], total: 0, loading: true, error: null });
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
    if (!live.version) return;
    // вернулись к ленте: список уже на экране, заново не грузим
    if (restored.current) { restored.current = null; return; }
    load(0);
  }, [backendFilter, live.version, live.industries]);

  useEffect(() => {
    if (!feed.loading && !feed.error) keep(cacheKey, { events: feed.events, total: feed.total });
  }, [feed, cacheKey]);

  useEffect(() => {
    if (!live.version) return undefined;
    let cancelled = false;
    // темы считаются без отбора по самим темам: иначе в списке остались бы только выбранные
    fetchTopics({ ...backendFilter, topicIds: [], sort: undefined, limit: TOPICS_LIMIT })
      .then((items) => !cancelled && setTopics(items))
      .catch(() => !cancelled && setTopics([]));
    return () => { cancelled = true; };
  }, [backendFilter, live.version]);

  const { events } = feed;
  const emptyText = feed.loading
    ? 'Загружаем новости...'
    : feed.error && `Не удалось загрузить новости: ${feed.error}`;

  const toggle = (key, value) => update({
    [key]: filter[key].includes(value) ? filter[key].filter((item) => item !== value) : [...filter[key], value],
  });

  // названия выбранного: темы могут не попасть в частые, тогда показывается номер
  const topicNames = Object.fromEntries(topics.map((topic) => [topic.id, topic.name]));
  const sourceNames = Object.fromEntries(live.sources.map((source) => [source.id, source.name]));
  const shownTopics = topics.filter((topic) => topic.name.includes(topicSearch.trim().toLowerCase()));

  const importanceValue = filter.min
    ? `${labelOf(IMPORTANCE, filter.min).toLowerCase()} ${filter.general ? 'события' : 'для вас'}`
    : '';
  const sourceValue = filter.sources.length
    ? summary(filter.sources.map((id) => sourceNames[id] || `источник ${id}`))
    : filter.scope ? labelOf(SOURCE_SCOPES, filter.scope) : '';
  const moreCount = filter.industries.length + (filter.abroad ? 1 : 0);
  const anyFilter = Boolean(filter.period || filter.min || filter.general || filter.regions.length || filter.abroad
    || filter.topics.length || filter.industries.length || filter.sources.length || filter.scope || filter.task);

  function resetFilters() {
    update({
      period: '', min: '', general: false, regions: [], abroad: '', topics: [], industries: [], sources: [], scope: '',
      task: false,
    });
  }

  return (
    <>
      <div className="page-head">
        <div>
          <h1>События</h1>
        </div>
      </div>

      <div className="events-search">
        <div className="search">
          <Icon name="search" />
          <input
            type="search"
            aria-label="Поиск по словам"
            placeholder="Поиск по словам, например: цены на бензин"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>
      </div>

      <div className="filter-bar" role="group" aria-label="Фильтры">
        <FilterDropdown label="Период" value={filter.period ? labelOf(PERIODS, filter.period) : ''}
                        active={Boolean(filter.period)} onClear={() => update({ period: '' })}>
          {(close) => (
            <Choice name="Период" options={PERIODS} value={filter.period}
                    onChange={(period) => { update({ period }); close(); }} />
          )}
        </FilterDropdown>

        <FilterDropdown label="Важность" value={importanceValue} active={Boolean(filter.min || filter.general)}
                        onClear={() => update({ min: '', general: false })}>
          <Choice name="Важность" options={IMPORTANCE} value={filter.min} onChange={(min) => update({ min })} />
          <div className="choice-title">Важность считать</div>
          <Choice name="Важность считать" options={IMPORTANCE_FOR} value={filter.general ? 'general' : ''}
                  onChange={(id) => update({ general: id === 'general' })} />
        </FilterDropdown>

        <FilterDropdown label="Регион" value={summary(filter.regions.map((code) => live.regionNames[code] || code))}
                        active={filter.regions.length > 0} onClear={() => update({ regions: [] })} wide>
          <RegionPicker regions={live.regions} value={filter.regions} onChange={(regions) => update({ regions })}
                        myRegion={live.myRegion} />
        </FilterDropdown>

        <FilterDropdown label="Источник" value={sourceValue} active={Boolean(sourceValue)}
                        onClear={() => update({ sources: [], scope: '' })}>
          <Choice name="Вид источников" options={SOURCE_SCOPES} value={filter.scope} onChange={(scope) => update({ scope })} />
          <div className="choice-title">Или отдельные источники</div>
          <Checks
            items={live.sources.map((source) => ({ id: source.id, label: source.name, hint: source.region ? source.region.name : 'всероссийский' }))}
            value={filter.sources}
            onToggle={(id) => toggle('sources', id)}
          />
        </FilterDropdown>

        <FilterDropdown label="Тема" value={summary(filter.topics.map((id) => topicNames[id] || `тема ${id}`))}
                        active={filter.topics.length > 0} onClear={() => update({ topics: [] })} wide>
          <p className="small muted choice-note">Темы выделяет система по текстам статей, сначала самые частые.</p>
          <div className="search">
            <Icon name="search" />
            <input type="search" aria-label="Поиск по темам" placeholder="Найти тему..." value={topicSearch}
                   onChange={(e) => setTopicSearch(e.target.value)} />
          </div>
          {shownTopics.length === 0 && <p className="muted">Тем не найдено.</p>}
          <Checks
            items={shownTopics.map((topic) => ({ id: topic.id, label: topic.name, hint: `статей: ${topic.count}` }))}
            value={filter.topics}
            onToggle={(id) => toggle('topics', id)}
          />
        </FilterDropdown>

        <FilterDropdown label="Ещё" value={moreCount ? `выбрано ${moreCount}` : ''} active={moreCount > 0}
                        onClear={() => update({ industries: [], abroad: '' })}>
          <div className="choice-title">Новости о загранице</div>
          <Choice name="Новости о загранице" options={ABROAD} value={filter.abroad} onChange={(abroad) => update({ abroad })} />
          <div className="choice-title">Отрасли</div>
          <Checks
            items={Object.entries(live.industries).map(([code, name]) => ({ id: code, label: name }))}
            value={filter.industries}
            onToggle={(code) => toggle('industries', code)}
          />
        </FilterDropdown>

        {anyFilter && <button type="button" className="link-btn filter-reset" onClick={resetFilters}>Сбросить все</button>}
      </div>

      {filter.task && (
        <div className="task-filter">
          <button type="button" className="chip" onClick={() => update({ task: false })}
                  aria-label="Показать все новости, не только по задаче">
            Только по вашей задаче <Icon name="close" />
          </button>
          <span className="small muted">
            Новости о вашем регионе и всероссийские, близкие к задаче. <Link to="/cabinet">Изменить задачу</Link>
          </span>
        </div>
      )}

      <div className="list-head">
        <p className="muted found">
          Найдено новостей: {feed.total.toLocaleString('ru-RU')}
          {events.length < feed.total && `, показаны первые ${events.length}`}
        </p>
        <FilterDropdown label="Порядок" value={labelOf(SORTS, filter.sort)} align="right">
          {(close) => (
            <Choice name="Порядок" options={SORTS} value={filter.sort} onChange={(sort) => { update({ sort }); close(); }} />
          )}
        </FilterDropdown>
      </div>

      <EventList events={events} emptyText={emptyText || 'Ничего не найдено. Измените условия или нажмите «Сбросить все».'} />
      {events.length > 0 && events.length < feed.total && (
        <button className="btn more-btn" disabled={feed.loading} onClick={() => load(events.length)}>
          {feed.loading ? 'Загружаем...' : `Показать еще ${Math.min(PAGE_SIZE, feed.total - events.length)}`}
        </button>
      )}
    </>
  );
}

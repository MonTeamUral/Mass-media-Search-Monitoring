import { useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useApp } from '../AppContext.jsx';
import { fetchNews, useLive } from '../live.jsx';
import EventList from '../components/EventList.jsx';
import Icon from '../components/Icon.jsx';
import TopicTree from '../components/TopicTree.jsx';

const PAGE_SIZE = 50;
// слова уходят в поиск, когда пользователь перестал печатать
const TYPING_PAUSE = 400;

export default function Events() {
  const [params] = useSearchParams();
  const { selectedTopics, setSelectedTopics } = useApp();
  // настоящие статьи; вида сообщения (тендер, отчет) у них пока нет, вместо него отбор по источнику
  const live = useLive();
  const [query, setQuery] = useState(params.get('q') || '');
  const [words, setWords] = useState(query);
  const [sourceId, setSourceId] = useState(params.get('source') || '');
  // на телефоне фильтры открываются поверх страницы
  const [panelOpen, setPanelOpen] = useState(false);
  // Отбирает сервер, сюда приходят страницы по PAGE_SIZE статей. total – сколько всего подходит под отбор
  const [feed, setFeed] = useState({ events: [], total: 0, loading: true, error: null });
  // номер последнего запроса: ответ на устаревший запрос (отбор успел смениться) не показывается
  const request = useRef(0);

  useEffect(() => {
    const timer = setTimeout(() => setWords(query), TYPING_PAUSE);
    return () => clearTimeout(timer);
  }, [query]);

  const filter = useMemo(() => ({ q: words, sourceId, topics: selectedTopics }), [words, sourceId, selectedTopics]);

  async function load(offset) {
    const id = ++request.current;
    setFeed((current) => ({ ...current, loading: true }));
    try {
      const page = await fetchNews({ ...filter, limit: PAGE_SIZE, offset }, live.industries);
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
  }, [filter, live.version, live.industries]);

  const { events } = feed;
  const emptyText = feed.loading
    ? 'Загружаем новости...'
    : feed.error && `Не удалось загрузить новости: ${feed.error}`;

  const activeFilters = selectedTopics.length + (sourceId ? 1 : 0);

  function reset() {
    setQuery('');
    setSourceId('');
    setSelectedTopics([]);
  }

  function removeTopic(topic) {
    setSelectedTopics((current) => current.filter((item) => item !== topic));
  }

  return (
    <>
      <div className="page-head">
        <div>
          <h1>События</h1>
          <p>Все найденные сообщения. Отметьте темы и условия справа, и список сразу изменится.</p>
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

      {selectedTopics.length > 0 && (
        <div className="tags chosen">
          <span className="muted">Выбранные темы:</span>
          {selectedTopics.map((topic) => (
            <button className="chip" aria-label={`Убрать: ${topic}`} onClick={() => removeTopic(topic)} key={topic}>
              {topic} <Icon name="close" />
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

        <aside className={panelOpen ? 'filter-panel open' : 'filter-panel'} aria-label="Темы и фильтры">
          <div className="filter-head">
            <h2 className="h-small">Темы и фильтры</h2>
            <button className="icon-btn filter-close" aria-label="Закрыть фильтры" onClick={() => setPanelOpen(false)}>
              <Icon name="close" />
            </button>
          </div>

          <div className="filter-body">
            <div className="field">
              <label htmlFor="f-source">Источник</label>
              <select id="f-source" value={sourceId} onChange={(e) => setSourceId(e.target.value)}>
                <option value="">Любой</option>
                {live.sources.map((source) => <option value={source.id} key={source.id}>{source.name}</option>)}
              </select>
            </div>
            <div className="filter-title">Темы, организации и отрасли</div>
            <TopicTree />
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

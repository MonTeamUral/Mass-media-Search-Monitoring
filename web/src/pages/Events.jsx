import { useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useApp } from '../AppContext.jsx';
import { useLive } from '../live.jsx';
import { matchesTopics } from '../filters.js';
import EventList from '../components/EventList.jsx';
import Icon from '../components/Icon.jsx';
import TopicTree from '../components/TopicTree.jsx';

export default function Events() {
  const [params] = useSearchParams();
  const { selectedTopics, setSelectedTopics } = useApp();
  // ТЕСТОВАЯ ВЕРСИЯ: настоящие статьи; приоритета и вида сообщения у них пока нет, вместо них отбор по источнику
  const live = useLive();
  const [query, setQuery] = useState(params.get('q') || '');
  const [sourceId, setSourceId] = useState(params.get('source') || '');
  // на телефоне фильтры открываются поверх страницы
  const [panelOpen, setPanelOpen] = useState(false);

  const words = query.trim().toLowerCase();
  const events = live.events.filter((event) =>
    (!sourceId || String(event.sourceId) === sourceId) &&
    (!words || `${event.title} ${event.summary} ${event.topics.join(' ')}`.toLowerCase().includes(words)) &&
    matchesTopics(event, selectedTopics));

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

      <p className="muted found">Показано сообщений: {events.length}</p>

      <div className="events-layout">
        <EventList events={events} emptyText={live.loading ? 'Загружаем новости...' : undefined} />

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
              Показать: {events.length}
            </button>
          </div>
        </aside>
      </div>
    </>
  );
}

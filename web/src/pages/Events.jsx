import { useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useApp } from '../AppContext.jsx';
import { EVENTS, PRIORITY_LABELS, TYPE_LABELS } from '../data.js';
import { matchesTopics } from '../filters.js';
import EventList from '../components/EventList.jsx';
import Icon from '../components/Icon.jsx';
import TopicTree from '../components/TopicTree.jsx';

function Options({ labels }) {
  return Object.entries(labels).map(([value, label]) => (
    <option value={value} key={value}>{label}</option>
  ));
}

export default function Events() {
  const [params] = useSearchParams();
  const { selectedTopics, setSelectedTopics } = useApp();
  const [query, setQuery] = useState(params.get('q') || '');
  const [priority, setPriority] = useState(params.get('priority') || '');
  const [type, setType] = useState(params.get('type') || '');
  // на телефоне фильтры открываются поверх страницы
  const [panelOpen, setPanelOpen] = useState(false);

  const words = query.trim().toLowerCase();
  const events = EVENTS.filter((event) =>
    (!priority || event.priority === priority) &&
    (!type || event.type === type) &&
    (!words || `${event.title} ${event.summary} ${event.topics.join(' ')}`.toLowerCase().includes(words)) &&
    matchesTopics(event, selectedTopics));

  const activeFilters = selectedTopics.length + (priority ? 1 : 0) + (type ? 1 : 0);

  function reset() {
    setQuery('');
    setPriority('');
    setType('');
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
        <EventList events={events} />

        <aside className={panelOpen ? 'filter-panel open' : 'filter-panel'} aria-label="Темы и фильтры">
          <div className="filter-head">
            <h2 className="h-small">Темы и фильтры</h2>
            <button className="icon-btn filter-close" aria-label="Закрыть фильтры" onClick={() => setPanelOpen(false)}>
              <Icon name="close" />
            </button>
          </div>

          <div className="filter-body">
            <div className="field">
              <label htmlFor="f-priority">Приоритет</label>
              <select id="f-priority" value={priority} onChange={(e) => setPriority(e.target.value)}>
                <option value="">Любой</option>
                <Options labels={PRIORITY_LABELS} />
              </select>
            </div>
            <div className="field">
              <label htmlFor="f-type">Вид сообщения</label>
              <select id="f-type" value={type} onChange={(e) => setType(e.target.value)}>
                <option value="">Любой</option>
                <Options labels={TYPE_LABELS} />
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

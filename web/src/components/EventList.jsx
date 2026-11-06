import { Link } from 'react-router-dom';
import { PRIORITY_LABELS } from '../data.js';
import { formatDate } from '../live.jsx';
import Icon from './Icon.jsx';
import RemoteImage from './RemoteImage.jsx';

export function PriorityBadge({ priority }) {
  // у настоящих новостей приоритета пока нет: его будет ставить GigaChat
  if (!priority) return null;
  return <span className={`priority priority-${priority}`}>{PRIORITY_LABELS[priority]}</span>;
}

export function Tags({ items, large }) {
  return (
    <div className={large ? 'tags large' : 'tags'}>
      {items.map((item) => <span className="tag" key={item}>{item}</span>)}
    </div>
  );
}

const EMPTY_TEXT = 'Ничего не найдено. Измените условия поиска или нажмите «Сбросить всё».';

export default function EventList({ events, emptyText = EMPTY_TEXT }) {
  // у статей не за сегодня рядом со временем видна дата
  const today = formatDate(new Date());
  if (!events.length) {
    return (
      <div className="event-list">
        <div className="empty">{emptyText}</div>
      </div>
    );
  }

  return (
    <div className="event-list">
      {events.map((event) => (
        <Link className="event" to={`/event/${event.id}`} key={event.id}>
          <RemoteImage src={event.image} className="event-thumb" fallback={<div className="icon-box"><Icon name="doc" /></div>} />
          <div>
            <div className="event-title">{event.title}</div>
            <Tags items={event.topics.slice(0, 3)} />
          </div>
          <div className="event-time">
            {event.shortDate && event.date !== today ? `${event.shortDate}, ${event.time}` : event.time}
            <span>{event.source}</span>
          </div>
          <PriorityBadge priority={event.priority} />
          <span className="event-arrow"><Icon name="chevronRight" /></span>
        </Link>
      ))}
    </div>
  );
}

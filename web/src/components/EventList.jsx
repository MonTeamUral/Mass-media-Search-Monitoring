import { Link } from 'react-router-dom';
import { formatDate, scoreBand } from '../live.jsx';
import Icon from './Icon.jsx';
import RemoteImage from './RemoteImage.jsx';

const BAND_WORDS = { high: 'высокий', medium: 'средний', low: 'низкий' };

// Приоритет 1–10: для меня (с учетом моего региона) и, если он другой, общий – во всплывающей подсказке
export function PriorityBadge({ score, general }) {
  if (!score) return null;
  const band = scoreBand(score);
  const hint = general && general !== score
    ? `Приоритет для вас ${score} из 10, для всех ${general}`
    : `Приоритет ${score} из 10`;
  return <span className={`priority priority-${band}`} title={hint}>{score} · {BAND_WORDS[band]}</span>;
}

export const ABROAD_LABELS = { only: 'Зарубежье', affects_russia: 'Зарубежье, влияет на Россию' };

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
            <div className="tags">
              {event.abroad && ABROAD_LABELS[event.abroad] && <span className="tag tag-abroad">{ABROAD_LABELS[event.abroad]}</span>}
              {event.topics.slice(0, 3).map((topic) => <span className="tag" key={topic}>{topic}</span>)}
            </div>
          </div>
          <div className="event-time">
            {event.shortDate && event.date !== today ? `${event.shortDate}, ${event.time}` : event.time}
            <span>{event.source}</span>
          </div>
          <PriorityBadge score={event.myScore} general={event.score} />
          <span className="event-arrow"><Icon name="chevronRight" /></span>
        </Link>
      ))}
    </div>
  );
}

import { Link } from 'react-router-dom';
import { forYouReason, formatDate, scoreBand } from '../live.jsx';
import Icon from './Icon.jsx';
import RemoteImage from './RemoteImage.jsx';

// Два разных балла 1–10. «Для вас» – насколько статья нужна именно вам (задача, регион, сфера): цветной.
// «Важность» – насколько значимо само событие, одна для всех: серая шкала из пяти делений.
export function ForYouBadge({ event }) {
  if (!event.myScore) return null;
  const reason = forYouReason(event);
  return (
    <span className={`for-you for-you-${scoreBand(event.myScore)}`}
          title={`Для вас ${event.myScore} из 10${reason ? `: ${reason}` : ''}`}>
      Для вас {event.myScore}
      {reason && <small>{reason}</small>}
    </span>
  );
}

// резонанс показывается рядом с важностью с этого числа изданий (ai-worker, COVERAGE_FACTOR_MIN)
const COVERAGE_SHOWN = 3;

// region – важность для региона статьи (в «Главное в регионе»), иначе для страны
export function ImportanceBadge({ event, region = false }) {
  const score = region ? event.localScore ?? event.score : event.score;
  if (!score) return null;
  const filled = Math.ceil(score / 2);
  const label = region ? 'В регионе' : 'Важность';
  return (
    <span className="importance"
          title={`${region ? 'Важность для региона' : 'Важность для страны'}: ${score} из 10`
            + `${event.coverage >= COVERAGE_SHOWN ? `, о событии написали изданий: ${event.coverage}` : ''}`
            + `${event.estimated ? ', оценено по похожим статьям' : ''}`}>
      <span className="meter" aria-hidden="true">
        {[1, 2, 3, 4, 5].map((step) => <i key={step} className={step <= filled ? 'on' : ''} />)}
      </span>
      {label} {score}{event.estimated ? '*' : ''}
      {event.coverage >= COVERAGE_SHOWN && <span className="coverage">· {event.coverage} СМИ</span>}
    </span>
  );
}

export function ScoreBadges({ event, region = false }) {
  return (
    <div className="scores">
      <ForYouBadge event={event} />
      <ImportanceBadge event={event} region={region} />
    </div>
  );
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

// importance="region" – рядом с «для вас» важность для региона статьи (блок «Главное в регионе»)
export default function EventList({ events, emptyText = EMPTY_TEXT, importance = 'country' }) {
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
          <ScoreBadges event={event} region={importance === 'region'} />
          <span className="event-arrow"><Icon name="chevronRight" /></span>
        </Link>
      ))}
    </div>
  );
}

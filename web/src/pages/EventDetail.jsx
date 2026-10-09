import { Link, useParams } from 'react-router-dom';
import { useApp } from '../AppContext.jsx';
import { EVENTS } from '../data.js';
import { PriorityBadge, Tags } from '../components/EventList.jsx';
import Icon from '../components/Icon.jsx';

const RELATED_LIMIT = 4;

export default function EventDetail() {
  const { id } = useParams();
  const { notify, dismissed, setDismissed } = useApp();
  const event = EVENTS.find((item) => item.id === Number(id));

  if (!event) {
    return (
      <>
        <Link className="back-link" to="/events"><Icon name="arrowLeft" /> Назад к списку</Link>
        <div className="card">Событие не найдено.</div>
      </>
    );
  }

  const isDismissed = dismissed.includes(event.id);
  const related = EVENTS
    .filter((item) => item.id !== event.id && item.topics.some((topic) => event.topics.includes(topic)))
    .slice(0, RELATED_LIMIT);

  function toggleDismissed() {
    if (isDismissed) {
      setDismissed((current) => current.filter((item) => item !== event.id));
      notify('Событие возвращено в сводку.');
    } else {
      setDismissed((current) => [...current, event.id]);
      notify('Событие отмечено как неважное и убрано из сводки. Система это учтёт.');
    }
  }

  return (
    <>
      <Link className="back-link" to="/events"><Icon name="arrowLeft" /> Назад к списку</Link>
      <div className="detail">
        <div>
          <h1>{event.title}</h1>
          <div className="detail-meta">
            <span className="source-mark" aria-hidden="true">{event.source.slice(0, 2).toUpperCase()}</span>
            <span>{event.source}</span>
            <span aria-hidden="true">·</span>
            <span>{event.date}, {event.time}</span>
            <span aria-hidden="true">·</span>
            <a href={event.url} target="_blank" rel="noopener noreferrer">https://{event.link}</a>
          </div>
          <Tags items={event.topics} large />

          {isDismissed && (
            <p className="muted dismissed-note">Вы отметили это событие как неважное. В сводку оно не попадает.</p>
          )}

          <div className="card">
            <h2 className="h-small">Краткое содержание</h2>
            <p>{event.summary}</p>

            <div className="why">
              <div className="icon-round"><Icon name="shield" /></div>
              <div>
                <h2>Почему важно</h2>
                <ul>
                  {event.why.map((reason) => <li key={reason}>{reason}</li>)}
                </ul>
              </div>
            </div>
          </div>

          <div className="btn-row">
            <a className="btn btn-primary" href={event.url} target="_blank" rel="noopener noreferrer">
              Открыть первоисточник <Icon name="external" />
            </a>
            <button className="btn" onClick={toggleDismissed}>
              {isDismissed ? 'Вернуть в сводку' : 'Это не важно'}
            </button>
          </div>
        </div>

        <div>
          <div className="card">
            <div className="side-head"><PriorityBadge priority={event.priority} /></div>
            <h2 className="h-small">Другие события по этим темам</h2>
            {related.length === 0 && <p className="muted">Других событий по этим темам пока нет.</p>}
            <ul className="side-list">
              {related.map((item) => (
                <li key={item.id}>
                  <Link to={`/event/${item.id}`}>
                    <div className="icon-box small"><Icon name="doc" /></div>
                    <div>
                      {item.title}
                      <div className="small muted">{item.time} · {item.source}</div>
                    </div>
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        </div>
      </div>
    </>
  );
}

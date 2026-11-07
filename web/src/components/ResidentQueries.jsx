import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { CONCERN, fetchQueries, searches } from '../api/queries.js';
import Icon from './Icon.jsx';

// Блок главной «Что ищут жители»: самые частые запросы-заботы моего региона за неделю (#33).
// Подробно – на странице «Запросы жителей»
const LIMIT = 3;
const DAYS = 7;

export default function ResidentQueries({ region, regionName, version }) {
  const [state, setState] = useState({ items: [], loading: true });

  useEffect(() => {
    if (!version) return undefined;
    let cancelled = false;
    const from = new Date();
    from.setDate(from.getDate() - (DAYS - 1));
    fetchQueries({ region, from, to: new Date(), view: 'mood', limit: LIMIT })
      .then((page) => !cancelled && setState({ items: page.items, loading: false }))
      .catch(() => !cancelled && setState({ items: [], loading: false }));
    return () => { cancelled = true; };
  }, [region, version]);

  return (
    <>
      <div className="section-head">
        <h2>Что ищут жители{regionName ? `: ${regionName}` : ''}</h2>
        <Link className="more-link" to="/queries">Все запросы <Icon name="arrowRight" /></Link>
      </div>
      <div className="event-list">
        {state.items.length === 0 && (
          <div className="empty">
            {state.loading ? 'Загружаем...' : 'За неделю среди частых запросов нет запросов о заботах жителей.'}
          </div>
        )}
        {state.items.map((item) => {
          const concern = CONCERN[item.concern];
          return (
            <Link className="menu-row" to="/queries" key={item.id}>
              <div className={`icon-box small${concern ? ` ${concern.tone}` : ''}`}><Icon name="search" /></div>
              <div>
                <div className="event-title">«{item.text}»</div>
                <div className="small muted">
                  {item.summary || (item.sphere ? item.sphere.name : 'Другое')} · {searches(item.traffic)}
                </div>
              </div>
              {concern ? <span className={`badge ${concern.tone}`}>{concern.label}</span> : <span className="event-arrow"><Icon name="chevronRight" /></span>}
            </Link>
          );
        })}
      </div>
    </>
  );
}

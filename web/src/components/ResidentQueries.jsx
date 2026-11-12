import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { CONCERN, fetchMoods, fetchQueries, moodSummary, queryTitle, searches } from '../api/queries.js';
import Icon from './Icon.jsx';

// Блок главной «Что волнует жителей» (#33): коротко – сколько тем и о чем, затем главные темы недели.
// Тема называется словами ИИ (что именно ищут), сам запрос – мелко ниже. Подробно – на странице «Запросы жителей»
const LIMIT = 4;
const DAYS = 7;

export default function ResidentQueries({ region, regionName, version }) {
  const [state, setState] = useState({ moods: null, items: [], country: false, loading: true });

  useEffect(() => {
    if (!version) return undefined;
    let cancelled = false;
    const from = new Date();
    from.setDate(from.getDate() - (DAYS - 1));
    const load = async () => {
      const filter = { region, from, to: new Date() };
      let moods = await fetchMoods(filter);
      // по части регионов поисковик не дает отдельных данных: тогда показываем всю Россию
      const country = Boolean(region) && !moods.available;
      if (country) moods = await fetchMoods({ ...filter, region: null });
      const page = await fetchQueries({ ...filter, region: country ? null : region, view: 'mood', limit: LIMIT });
      return { moods, items: page.items, country };
    };
    load()
      .then((data) => !cancelled && setState({ ...data, loading: false }))
      .catch(() => !cancelled && setState({ moods: null, items: [], country: false, loading: false }));
    return () => { cancelled = true; };
  }, [region, version]);

  const place = state.country ? 'вся Россия' : regionName;
  const summary = moodSummary(state.moods, 'За неделю');

  return (
    <>
      <div className="section-head">
        <h2>Что волнует жителей{place ? `: ${place}` : ''}</h2>
        <Link className="more-link" to="/queries">Подробнее <Icon name="arrowRight" /></Link>
      </div>
      <div className="event-list resident-queries">
        {summary && <p className="rq-summary">{summary}</p>}
        {state.items.length === 0 && (
          <div className="empty">
            {state.loading ? 'Загружаем...' : 'За неделю жители не искали в интернете ничего о повседневных заботах.'}
          </div>
        )}
        {state.items.map((item) => {
          const concern = CONCERN[item.concern];
          return (
            <Link className="menu-row" to="/queries" key={item.id}>
              <div className={`icon-box small${concern ? ` ${concern.tone}` : ''}`}><Icon name="search" /></div>
              <div className="rq-body">
                <div className="event-title rq-title">{queryTitle(item)}</div>
                <div className="small muted">
                  {concern && <span className={`badge ${concern.tone} rq-badge`}>{concern.label}</span>}
                  {item.sphere ? item.sphere.name : 'Другое'} · искали «{item.text}» · {searches(item.traffic)}
                </div>
              </div>
              <span className="event-arrow"><Icon name="chevronRight" /></span>
            </Link>
          );
        })}
      </div>
    </>
  );
}

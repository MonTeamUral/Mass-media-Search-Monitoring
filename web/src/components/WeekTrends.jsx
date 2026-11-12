import { Link } from 'react-router-dom';

// Тенденции недели на главной: темы строками в две колонки, полоска – сколько статей относительно самой частой.
// Рост показывается, только если прошлую неделю можно сравнить (comparable): до 9 ноября источников было в 20 раз
// меньше, и «рост» был у всех тем. Тогда это просто самые обсуждаемые темы недели

export function articlesWord(count) {
  const n = Math.abs(count) % 100;
  const last = n % 10;
  if (n > 10 && n < 20) return 'статей';
  if (last === 1) return 'статья';
  return last >= 2 && last <= 4 ? 'статьи' : 'статей';
}

// подпись роста: «+45%» или «новая тема» (неделей ранее статей не было)
export const changeLabel = (trend) => (trend.change === null ? 'новая тема' : `+${trend.change}%`);

export default function WeekTrends({ trends, comparable, loading }) {
  const max = Math.max(1, ...trends.map((trend) => trend.now));
  return (
    <section className="card week-trends" aria-labelledby="week-trends-title">
      <div className="week-trends-head">
        <h2 id="week-trends-title" className="h-small">Тенденции недели</h2>
        <p className="small muted">
          {comparable
            ? 'Темы, о которых за 7 дней стали писать заметно чаще, чем неделей ранее.'
            : 'О чем больше всего писали за 7 дней. Рост против прошлой недели появится, когда наберутся две полные недели сбора.'}
        </p>
      </div>
      {trends.length === 0 && (
        <p className="muted">
          {loading ? 'Загружаем...' : 'За неделю ни одна тема не стала заметно чаще, чем неделей ранее.'}
        </p>
      )}
      {trends.length > 0 && (
        <ol className="week-trends-list">
          {trends.map((trend) => (
            <li key={trend.id}>
              <Link to={`/events?topic=${trend.id}&period=week`} title="Показать статьи по теме">
                <span className="wt-name">{trend.name}</span>
                <span className="wt-count">
                  {trend.now.toLocaleString('ru-RU')} {articlesWord(trend.now)}
                  {comparable && <span className="wt-change">{changeLabel(trend)}</span>}
                </span>
                <span className="wt-bar" aria-hidden="true"><span style={{ width: `${(trend.now / max) * 100}%` }} /></span>
              </Link>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

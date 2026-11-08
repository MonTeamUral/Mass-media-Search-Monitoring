import { Link } from 'react-router-dom';
import Icon from './Icon.jsx';

// Выводы за период от модели (#30, п.13): главное, мой регион, тенденции, на что обратить внимание.
// У каждого вывода – номера статей, на которых он основан, ссылками на статьи
export default function DigestCard({ digest, loading, error, locked }) {
  if (locked) {
    return (
      <div className="card digest">
        <div className="digest-head"><Icon name="assistant" /> <h2 className="h-small">Главное за период</h2></div>
        <p className="muted">
          Выводы ИИ о главном за период видны после входа. <Link to="/login" state={{ from: '/' }}>Войти</Link>
        </p>
      </div>
    );
  }
  if (loading) {
    return (
      <div className="card digest">
        <div className="digest-head"><Icon name="assistant" /> <h2 className="h-small">Главное за период</h2></div>
        <p className="muted">ИИ читает самые важные статьи и пишет выводы, это занимает до минуты...</p>
      </div>
    );
  }
  if (error || !digest) return null;
  if (!digest.available) {
    return (
      <div className="card digest">
        <div className="digest-head"><Icon name="assistant" /> <h2 className="h-small">Главное за период</h2></div>
        <p className="muted">
          {digest.articles.length
            ? 'Сейчас ИИ не смог составить выводы. Ниже ключевые события, выводы появятся при следующем обновлении.'
            : 'За выбранный период статей нет.'}
        </p>
      </div>
    );
  }
  return (
    <div className="card digest">
      <div className="digest-head">
        <Icon name="assistant" /> <h2 className="h-small">Главное за период</h2>
        <span className="small muted">выводы ИИ по {digest.articles.length} самым важным статьям</span>
      </div>
      {digest.sections.map((section) => (
        <div className="digest-section" key={section.id}>
          {section.id !== 'main' && <div className="digest-title">{section.title}</div>}
          <ul className={section.id === 'main' ? 'digest-points digest-main' : 'digest-points'}>
            {section.points.map((point) => (
              <li key={point.text}>
                {point.text}
                {point.refs.map((article) => (
                  <Link className="digest-ref" to={`/event/${article.id}`} title={article.title} key={article.n}>
                    {article.n}
                  </Link>
                ))}
              </li>
            ))}
          </ul>
        </div>
      ))}
      <p className="small muted digest-note">
        Выводы составляет ИИ по выжимкам статей. Цифра у вывода – статья, на которой он основан: проверьте
        первоисточник, прежде чем использовать вывод в работе.
      </p>
    </div>
  );
}

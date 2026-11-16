import { useState } from 'react';
import { Link } from 'react-router-dom';
import Icon from './Icon.jsx';

// свернута ли карточка: запоминается в браузере, чтобы не разворачивалась заново при каждом заходе
const COLLAPSED_KEY = 'digestCollapsed';

function readCollapsed() {
  try { return localStorage.getItem(COLLAPSED_KEY) === '1'; } catch { return false; }
}

// Выводы за период от модели (#30, п.13): главное, мой регион, тенденции, на что обратить внимание.
// У каждого вывода – номера статей, на которых он основан, ссылками на статьи.
// Карточка большая, поэтому сворачивается до шапки
export default function DigestCard({ digest, loading, error, locked }) {
  const [collapsed, setCollapsed] = useState(readCollapsed);

  if (!locked && !loading && (error || !digest)) return null;

  const toggle = () => {
    const next = !collapsed;
    setCollapsed(next);
    try { localStorage.setItem(COLLAPSED_KEY, next ? '1' : '0'); } catch { /* состояние живет до перезагрузки */ }
  };

  const ready = !locked && !loading && digest.available;

  let body;
  if (locked) {
    body = (
      <p className="muted">
        Выводы ИИ о главном за период видны после входа. <Link to="/login" state={{ from: '/' }}>Войти</Link>
      </p>
    );
  } else if (loading) {
    body = <p className="muted">ИИ читает самые важные статьи и пишет выводы, это занимает до минуты...</p>;
  } else if (!digest.available) {
    body = (
      <p className="muted">
        {digest.note
          || (digest.articles.length
            ? 'Сейчас ИИ не смог составить выводы. Выше ключевые события, выводы появятся при следующем обновлении.'
            : 'За выбранный период статей нет.')}
      </p>
    );
  } else {
    body = (
      <>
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
      </>
    );
  }

  return (
    <div className={collapsed ? 'card digest collapsed' : 'card digest'}>
      <div className="digest-head">
        <Icon name="assistant" /> <h2 className="h-small">Главное за период</h2>
        {ready && <span className="small muted digest-sub">выводы ИИ по {digest.articles.length} самым важным статьям</span>}
        <button
          className="btn digest-toggle"
          aria-expanded={!collapsed}
          aria-controls="digest-body"
          onClick={toggle}
        >
          {collapsed ? 'Развернуть' : 'Свернуть'} <Icon name={collapsed ? 'chevronDown' : 'chevronUp'} />
        </button>
      </div>
      {!collapsed && <div id="digest-body">{body}</div>}
    </div>
  );
}

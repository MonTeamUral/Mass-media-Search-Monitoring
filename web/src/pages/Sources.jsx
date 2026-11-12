import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useApp } from '../AppContext.jsx';
import { useAuth } from '../auth.jsx';
import { api } from '../api/client.js';
import { SOURCE_STATE_LABELS, useLive } from '../live.jsx';
import Icon from '../components/Icon.jsx';

// Таблица одной группы источников: всероссийских или региональных
function SourceTable({ sources, regional, canHide, busy, onToggle }) {
  return (
    <div className="table-wrap">
      <table className="table">
        <thead>
          <tr>
            <th>Источник</th>
            {regional && <th>Регион</th>}
            <th>Вид</th><th>Надежность</th><th>Сбор</th><th>Последний сбор</th>
            <th>Найдено за сутки</th><th>Всего</th><th>Выжимки с расхождениями</th>
            {canHide && <th>Показывать мне</th>}
          </tr>
        </thead>
        <tbody>
          {sources.map((source) => (
            <tr key={source.id}>
              <td>
                <div className="cell-main">
                  <div className="icon-box small"><Icon name="sources" /></div>
                  <Link to={`/events?source=${source.id}`}>{source.name}</Link>
                </div>
              </td>
              {regional && <td data-label="Регион">{source.region.name}</td>}
              <td data-label="Вид">{source.kind}</td>
              <td data-label="Надежность">{source.trust}</td>
              <td data-label="Сбор">
                <span className={`priority source-state-${source.state}`}>{SOURCE_STATE_LABELS[source.state] || source.state}</span>
              </td>
              <td data-label="Последний сбор">{source.last}</td>
              <td data-label="Найдено за сутки">{source.found}</td>
              <td data-label="Всего">{source.total}</td>
              <td data-label="Выжимки с расхождениями">{source.summaryIssues}</td>
              {canHide && (
                <td data-label="Показывать мне">
                  <label className="toggle">
                    <input
                      type="checkbox"
                      checked={!source.hidden}
                      disabled={busy === source.id}
                      onChange={() => onToggle(source)}
                    />
                    {source.hidden ? 'Скрыт' : 'Да'}
                  </label>
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function Sources() {
  // источники из таблицы sources: регион, как идет сбор, скрыл ли их пользователь
  const { sources, reload } = useLive();
  const { user } = useAuth();
  const { notify } = useApp();
  const [busy, setBusy] = useState(null);
  const federal = sources.filter((source) => !source.region);
  const regional = sources.filter((source) => source.region);

  async function toggleHidden(source) {
    setBusy(source.id);
    try {
      await api(`/sources/${source.id}/hidden`, { method: source.hidden ? 'DELETE' : 'PUT' });
      await reload();
      notify(source.hidden
        ? `Источник «${source.name}» снова показывается в ленте.`
        : `Источник «${source.name}» скрыт: его статей не будет в вашей ленте, на главной и в поиске.`);
    } catch (error) {
      notify(`Не удалось изменить источник: ${error.message}`);
    }
    setBusy(null);
  }

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Источники</h1>
          <p>Откуда система собирает информацию. Сбор идёт автоматически каждые 15 минут.</p>
        </div>
      </div>

      <h2 className="source-group">Всероссийские СМИ и ведомства</h2>
      <SourceTable sources={federal} canHide={Boolean(user)} busy={busy} onToggle={toggleHidden} />

      <h2 className="source-group">Региональные СМИ</h2>
      <SourceTable sources={regional} regional canHide={Boolean(user)} busy={busy} onToggle={toggleHidden} />

      <section className="card source-legend" aria-labelledby="source-legend-title">
        <h2 className="h-small" id="source-legend-title">Как читать таблицу</h2>
        <div className="source-legend-grid">
          <div>
            <h3>Сбор</h3>
            <dl className="legend-list">
              <dt><span className="priority source-state-ok">{SOURCE_STATE_LABELS.ok}</span></dt>
              <dd>Источник опрашивается вовремя</dd>
              <dt><span className="priority source-state-late">{SOURCE_STATE_LABELS.late}</span></dt>
              <dd>Давно не удавалось опросить, новые статьи придут позже</dd>
              <dt><span className="priority source-state-disabled">Отключен</span></dt>
              <dd>Администратор выключил источник для всех</dd>
            </dl>
          </div>
          <div>
            <h3>Надежность</h3>
            <dl className="legend-list">
              <dt>Официальный</dt>
              <dd>Госорган или регулятор, первоисточник решений и цифр. Повышает важность статьи</dd>
              <dt>СМИ</dt>
              <dd>Издания и информагентства</dd>
              <dt>Прочий</dt>
              <dd>Агрегаторы, блоги и каналы</dd>
            </dl>
          </div>
          <div>
            <h3>Другие колонки</h3>
            <dl className="legend-list">
              <dt>Выжимки с расхождениями</dt>
              <dd>Сколько выжимок ИИ не прошли сверку с текстом статьи</dd>
              <dt>Показывать мне</dt>
              <dd>
                {user
                  ? 'Снимите галочку, и статьи источника пропадут из вашей ленты, с главной и из поиска. '
                    + 'У других пользователей источник останется'
                  : <><Link to="/login" state={{ from: '/sources' }}>Войдите</Link>, чтобы скрыть у себя ненужные источники</>}
              </dd>
            </dl>
          </div>
        </div>
      </section>
    </>
  );
}

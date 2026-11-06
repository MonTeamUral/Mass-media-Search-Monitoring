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

      <p className="small muted chat-note">
        Сбор. Работает: источник опрашивается вовремя. Задерживается: его давно не удавалось опросить, новые статьи
        могут прийти позже. Отключен администратором: источник выключен для всех пользователей.
      </p>
      <p className="small muted chat-note">
        {user
          ? 'Показывать мне. Снимите галочку, чтобы статьи источника не попадали в вашу ленту, на главную и в поиск. '
            + 'У других пользователей источник останется.'
          : 'Войдите в кабинет, чтобы скрыть у себя источники, которые вам не нужны.'}
      </p>
      <p className="small muted chat-note">
        Надежность. Официальный: госорган или регулятор, первоисточник решений и цифр. СМИ: издания
        и информагентства. Прочий: агрегаторы, блоги и каналы. Официальный источник повышает приоритет статьи.
        В колонке «Выжимки с расхождениями» видно, сколько выжимок ИИ не прошли сверку с текстом статьи.
      </p>
      <p className="small muted chat-note">
        Список источников согласован с заказчиком. Чтобы добавить источник, обратитесь к администратору системы.
      </p>
    </>
  );
}

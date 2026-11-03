import { useLive } from '../live.jsx';
import Icon from '../components/Icon.jsx';

export default function Sources() {
  // ТЕСТОВАЯ ВЕРСИЯ: источники из таблицы sources
  const { sources: SOURCES } = useLive();
  return (
    <>
      <div className="page-head">
        <div>
          <h1>Источники</h1>
          <p>Откуда система собирает информацию. Сбор идёт автоматически каждые 15 минут.</p>
        </div>
      </div>

      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>Источник</th><th>Вид</th><th>Надежность</th><th>Состояние</th><th>Последний сбор</th>
              <th>Найдено за сутки</th><th>Всего</th><th>Выжимки с расхождениями</th>
            </tr>
          </thead>
          <tbody>
            {SOURCES.map((source) => (
              <tr key={source.name}>
                <td>
                  <div className="cell-main">
                    <div className="icon-box small"><Icon name="sources" /></div>
                    {source.name}
                  </div>
                </td>
                <td data-label="Вид">{source.kind}</td>
                <td data-label="Надежность">{source.trust}</td>
                <td data-label="Состояние">
                  {source.ok
                    ? <span className="priority priority-low">Включён</span>
                    : <span className="priority priority-high">Выключен</span>}
                </td>
                <td data-label="Последний сбор">{source.last}</td>
                <td data-label="Найдено за сутки">{source.found}</td>
                <td data-label="Всего">{source.total}</td>
                <td data-label="Выжимки с расхождениями">{source.summaryIssues}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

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

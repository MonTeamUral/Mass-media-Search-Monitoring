import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useApp } from '../AppContext.jsx';
import { useAuth } from '../auth.jsx';
import { api } from '../api/client.js';
import { formatDateTime, formatNumber } from '../format.js';
import Icon from '../components/Icon.jsx';
import { DEFAULT_REGION, useLive } from '../live.jsx';

const TASK_LIMIT = 2000;

export default function Cabinet() {
  const { user, logout } = useAuth();

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Кабинет</h1>
          <p>Укажите, чем вы сейчас заняты: ассистент будет подбирать новости под вашу отрасль и задачу.</p>
        </div>
        <div className="page-head-side">
          <div className="updated">
            Вы вошли как
            <strong>{user.email}</strong>
          </div>
          <button className="btn" type="button" onClick={logout}>
            <Icon name="logout" />
            Выйти
          </button>
        </div>
      </div>

      {user.is_admin && (
        <Link className="card admin-link" to="/admin">
          <div className="icon-box"><Icon name="trend" /></div>
          <div>
            <h2 className="h-small">Аналитика</h2>
            <p className="muted">Кто и как пользуется системой</p>
          </div>
          <Icon name="chevronRight" />
        </Link>
      )}
      <FocusCard />
      <ConnectCard />
      <TelegramCard />
      <SystemCard />
    </>
  );
}

function FocusCard() {
  const { notify } = useApp();
  const [industries, setIndustries] = useState(null);
  const [focus, setFocus] = useState(null);
  const [industry, setIndustry] = useState('');
  const [task, setTask] = useState('');
  const [region, setRegion] = useState('');
  const [saving, setSaving] = useState(false);
  // справочник регионов и общий контекст: после сохранения кабинет пересчитывает приоритет для меня
  const live = useLive();
  const [error, setError] = useState(null);

  useEffect(() => {
    Promise.all([api('/industries'), api('/focus')])
      .then(([list, current]) => {
        setIndustries(list);
        setFocus(current);
        setIndustry(current.industry_code ?? '');
        setTask(current.task_text);
        setRegion(current.region_code ?? '');
      })
      .catch(setError);
  }, []);

  async function save(event) {
    event.preventDefault();
    setError(null);
    setSaving(true);
    try {
      const saved = await api('/focus', {
        method: 'PUT',
        body: { industry_code: industry || null, task_text: task.trim(), region_code: region || null },
      });
      setFocus(saved);
      setTask(saved.task_text);
      live.reload();
      notify('Фокус сохранён. Ассистент учтёт его со следующего вопроса, приоритет для вас уже пересчитан.');
    } catch (failure) {
      setError(failure);
    }
    setSaving(false);
  }

  return (
    <section className="card" aria-labelledby="focus-title">
      <h2 id="focus-title">Мой фокус</h2>
      {!industries && !error && <p className="muted">Загружаем…</p>}
      {error && !industries && <div className="form-error" role="alert">{error.message}</div>}

      {industries && (
        <form className="form" onSubmit={save}>
          {error && <div className="form-error" role="alert">{error.message}</div>}

          <div className="field">
            <label htmlFor="industry">Отрасль</label>
            <select id="industry" value={industry} onChange={(event) => setIndustry(event.target.value)}>
              <option value="">Не выбрана: новости всех отраслей</option>
              {industries.map((item) => <option key={item.code} value={item.code}>{item.name}</option>)}
            </select>
          </div>

          <div className="field">
            <label htmlFor="region">Мой регион</label>
            <select id="region" value={region} onChange={(event) => setRegion(event.target.value)} aria-describedby="region-hint">
              <option value="">По умолчанию: {live.regionNames[DEFAULT_REGION] || 'Свердловская область'}</option>
              {[...live.regions].sort((a, b) => a.name.localeCompare(b.name, 'ru')).map((item) => (
                <option key={item.code} value={item.code}>{item.name}</option>
              ))}
            </select>
            <span className="field-hint" id="region-hint">
              Новости о вашем регионе с решениями властей, ценами и событиями для многих жителей получают
              приоритет выше: так считается «приоритет для вас» в ленте и на главной.
            </span>
          </div>

          <div className="field">
            <label htmlFor="task">Текущая задача</label>
            <textarea
              id="task"
              rows={4}
              maxLength={TASK_LIMIT}
              value={task}
              onChange={(event) => setTask(event.target.value)}
              placeholder="Например: оценить влияние санкций на экспорт газа"
              aria-describedby="task-hint"
            />
            <span className="field-hint" id="task-hint">
              Опишите своими словами, над чем работаете. Ассистент учитывает задачу в ответах, а на главной
              и в сводке ИИ новости, близкие к ней, идут отдельным блоком.
              {' '}{formatNumber(task.length)} из {formatNumber(TASK_LIMIT)} символов.
            </span>
          </div>

          <div className="form-actions">
            <button className="btn btn-primary" type="submit" disabled={saving}>
              {saving ? 'Сохраняем…' : 'Сохранить фокус'}
            </button>
            {focus?.updated_at && <span className="small muted">Изменён {formatDateTime(focus.updated_at)}</span>}
          </div>
        </form>
      )}
    </section>
  );
}

function ConnectCard() {
  const [count, setCount] = useState(null);

  useEffect(() => {
    api('/tokens').then((tokens) => setCount(tokens.length)).catch(() => setCount(null));
  }, []);

  return (
    <section className="card" aria-labelledby="connect-title">
      <h2 id="connect-title">Подключение ассистента</h2>
      <div className="connect-row">
        <div className="icon-box"><Icon name="key" /></div>
        <div>
          <p>
            Ассистент (Cursor, Claude Desktop и другие программы с поддержкой MCP) подключается к системе по вашему
            личному ключу доступа и ищет новости с учётом фокуса.
          </p>
          {count !== null && (
            <p className="small muted">
              {count === 0 ? 'Ключей пока нет.' : `Действующих ключей: ${formatNumber(count)}.`}
            </p>
          )}
        </div>
        <Link className="btn" to="/cabinet/connect">
          Подключить ассистента
          <Icon name="arrowRight" />
        </Link>
      </div>
    </section>
  );
}

// ключ доступа бота: по этому имени кабинет узнает, что бот уже подключали
const TELEGRAM_KEY = 'Telegram-бот';

// Telegram-бот (#31): кнопка создает ключ доступа и открывает бота по ссылке t.me/<бот>?start=<ключ>.
// Бот не настроен на сервере (нет адреса) – блока нет
function TelegramCard() {
  const { notify } = useApp();
  const [bot, setBot] = useState(null);
  const [keys, setKeys] = useState([]);
  const [link, setLink] = useState(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api('/telegram').then((data) => setBot(data.username)).catch(() => setBot(null));
    api('/tokens').then((tokens) => setKeys(tokens.filter((token) => token.name === TELEGRAM_KEY))).catch(() => {});
  }, []);

  async function connect() {
    // вкладка открывается сразу по нажатию, иначе браузер ее заблокирует; адрес подставляется, когда ключ готов
    const tab = window.open('', '_blank');
    setBusy(true);
    try {
      const created = await api('/tokens', { method: 'POST', body: { name: TELEGRAM_KEY } });
      const url = `https://t.me/${bot}?start=${created.token}`;
      setLink(url);
      setKeys((current) => [created, ...current]);
      if (tab) {
        tab.opener = null;
        tab.location.href = url;
      }
    } catch (failure) {
      tab?.close();
      notify(failure.message);
    }
    setBusy(false);
  }

  if (!bot) return null;
  return (
    <section className="card" aria-labelledby="telegram-title">
      <h2 id="telegram-title">Telegram-бот</h2>
      <div className="connect-row">
        <div className="icon-box"><Icon name="send" /></div>
        <div>
          <p>
            Бот @{bot} присылает в Telegram важные новости вашего региона и утреннюю сводку, отвечает на вопросы
            по собранным статьям. После подключения он знает ваш регион.
          </p>
          {link
            ? (
              <p className="small">
                Telegram откроется в новой вкладке: нажмите в нем «Запустить». Не открылся –{' '}
                <a href={link} target="_blank" rel="noreferrer">откройте ссылку</a>.
              </p>
            )
            : keys.length > 0 && (
              <p className="small muted">
                Бот подключен. Отключить его – отозвать ключ «{TELEGRAM_KEY}» в разделе «Подключение ассистента».
              </p>
            )}
        </div>
        <button className="btn" type="button" onClick={connect} disabled={busy}>
          {busy ? 'Готовим ссылку…' : keys.length ? 'Подключить заново' : 'Подключить Telegram'}
          <Icon name="arrowRight" />
        </button>
      </div>
    </section>
  );
}

function SystemCard() {
  const [stats, setStats] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    api('/stats').then(setStats).catch(setError);
  }, []);

  return (
    <section className="card" aria-labelledby="system-title">
      <h2 id="system-title">Состояние системы</h2>
      {error && <div className="form-error" role="alert">{error.message}</div>}
      {!stats && !error && <p className="muted">Загружаем…</p>}
      {stats && (
        <dl className="kv">
          <dt>Новостей в базе</dt>
          <dd>{formatNumber(stats.news_total)}</dd>
          <dt>Готовы к поиску</dt>
          <dd>{formatNumber(stats.news_by_status.indexed)}</dd>
          <dt>Ждут обработки</dt>
          <dd>{formatNumber(stats.news_by_status.new + stats.news_by_status.processing)}</dd>
          <dt>Не удалось обработать</dt>
          <dd>{formatNumber(stats.news_by_status.failed)}</dd>
          <dt>Подключено источников</dt>
          <dd>{formatNumber(stats.sources_enabled)}</dd>
          <dt>Последняя новость найдена</dt>
          <dd>{formatDateTime(stats.last_collected_at) ?? 'Пока ни одной'}</dd>
          <dt>Последняя обработана</dt>
          <dd>{formatDateTime(stats.last_indexed_at) ?? 'Пока ни одной'}</dd>
        </dl>
      )}
    </section>
  );
}

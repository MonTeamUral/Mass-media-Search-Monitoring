import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useApp } from '../AppContext.jsx';
import { useAuth } from '../auth.jsx';
import { fromIsoDate, useLive } from '../live.jsx';
import { useRemembered } from '../remember.js';
import FilterDropdown, { Choice } from '../components/FilterDropdown.jsx';
import Icon from '../components/Icon.jsx';
import {
  CONCERN,
  addStopPhrase,
  decideQuery,
  deleteStopPhrase,
  fetchMoods,
  fetchQueries,
  fetchQuery,
  fetchStoplist,
  hiddenReason,
  moodSummary,
  queryTitle,
  searches,
  topicsWord,
} from '../api/queries.js';

// Что ищут жители в поисковике и о чем беспокоятся (#33). Запросы-развлечения и переходы на сайты убирает ИИ,
// человек может поправить: скрыть запрос, вернуть скрытый или добавить слово-фильтр.

const PERIODS = [
  { id: 'today', label: 'Сегодня', days: 0, before: 'вчера', summary: 'Сегодня' },
  { id: 'week', label: 'За неделю', days: 6, before: 'неделей ранее', summary: 'За неделю' },
  { id: 'month', label: 'За месяц', days: 29, before: 'месяцем ранее', summary: 'За месяц' },
];
const LIST_LIMIT = 50;

function daysAgo(n) {
  const day = new Date();
  day.setDate(day.getDate() - n);
  return day;
}

const dayMonth = (value) => fromIsoDate(value).toLocaleDateString('ru-RU', { day: 'numeric', month: 'long' });

function daysLabel(item) {
  return item.first_day === item.last_day
    ? dayMonth(item.first_day)
    : `${dayMonth(item.first_day)} – ${dayMonth(item.last_day)}`;
}

function updatedLabel(value) {
  if (!value) return 'еще не собирались';
  const date = new Date(value);
  return `${date.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' })}, ${date.toLocaleDateString('ru-RU', { day: 'numeric', month: 'long' })}`;
}

export default function Queries() {
  const live = useLive();
  const { user } = useAuth();
  const { notify } = useApp();
  const [where, setWhere] = useRemembered('queries.where', 'region');
  const [periodId, setPeriodId] = useRemembered('queries.period', 'week');
  // выбранная сфера: {id, name}; id null – «Другое», настроения без сферы
  const [sphere, setSphere] = useRemembered('queries.sphere', null);
  const [moods, setMoods] = useState({ data: null, loading: true, error: null });
  const [list, setList] = useState({ items: [], total: 0, loading: true, error: null });
  const [hidden, setHidden] = useState({ open: false, items: [], total: 0, loading: false });
  // после решения человека списки загружаются заново
  const [version, setVersion] = useState(0);

  const period = PERIODS.find((item) => item.id === periodId);
  const region = where === 'region' ? live.myRegion : null;
  const regionName = live.regionNames[live.myRegion];
  const filter = { region, from: daysAgo(period.days), to: daysAgo(0) };
  const filterKey = `${region}|${periodId}`;

  useEffect(() => {
    if (!live.version) return undefined;
    let cancelled = false;
    setMoods((current) => ({ ...current, loading: true }));
    fetchMoods(filter)
      .then((data) => !cancelled && setMoods({ data, loading: false, error: null }))
      .catch((error) => !cancelled && setMoods({ data: null, loading: false, error: error.message }));
    return () => { cancelled = true; };
  }, [filterKey, live.version, version]);

  useEffect(() => {
    if (!live.version) return undefined;
    let cancelled = false;
    setList((current) => ({ ...current, loading: true }));
    const sphereId = sphere ? sphere.id ?? 0 : undefined;
    fetchQueries({ ...filter, view: 'mood', sphere: sphereId, limit: LIST_LIMIT })
      .then((page) => !cancelled && setList({ items: page.items, total: page.total, loading: false, error: null }))
      .catch((error) => !cancelled && setList({ items: [], total: 0, loading: false, error: error.message }));
    return () => { cancelled = true; };
  }, [filterKey, sphere, live.version, version]);

  useEffect(() => {
    if (!hidden.open) return undefined;
    let cancelled = false;
    setHidden((current) => ({ ...current, loading: true }));
    fetchQueries({ ...filter, view: 'hidden', limit: LIST_LIMIT })
      .then((page) => !cancelled && setHidden((current) => ({ ...current, items: page.items, total: page.total, loading: false })))
      .catch(() => !cancelled && setHidden((current) => ({ ...current, items: [], loading: false })));
    return () => { cancelled = true; };
  }, [hidden.open, filterKey, version]);

  async function decide(item, decision, message) {
    try {
      await decideQuery(item.id, decision);
      notify(message);
      setVersion((current) => current + 1);
    } catch (error) {
      notify(error.message);
    }
  }

  const data = moods.data;
  // сравнение с прошлым периодом – только если за него что-то собрано: иначе «было 0» у всех сфер сбивает с толку
  const compare = Boolean(data?.total.prev_queries);
  const spheres = (data?.spheres || [])
    .filter((item) => item.queries > 0 || (compare && item.prev_queries > 0))
    .sort((a, b) => b.traffic - a.traffic || b.queries - a.queries);
  const active = spheres.filter((item) => item.queries > 0);
  const summary = moodSummary(data, period.summary);

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Запросы жителей</h1>
          <p>Что жители ищут в интернете о повседневных заботах: цены, ЖКХ, пенсии, работа, дороги.</p>
        </div>
        <div className="updated">
          Обновлено
          <strong>{updatedLabel(data?.updated_at)}</strong>
        </div>
      </div>

      <div className="queries-filters" role="group" aria-label="Отбор запросов">
        <div className="segmented" role="group" aria-label="Где">
          <button type="button" aria-pressed={where === 'region'} onClick={() => { setWhere('region'); setSphere(null); }}>
            {regionName || 'Мой регион'}
          </button>
          <button type="button" aria-pressed={where === 'country'} onClick={() => { setWhere('country'); setSphere(null); }}>
            Вся Россия
          </button>
        </div>
        <FilterDropdown label="Период" value={period.label}>
          {(close) => (
            <Choice name="Период" options={PERIODS} value={periodId}
                    onChange={(id) => { setPeriodId(id); setSphere(null); close(); }} />
          )}
        </FilterDropdown>
      </div>

      {data && !data.available && (
        <div className="notice offline">
          По региону «{regionName}» поисковик не дает отдельных данных.{' '}
          <button type="button" className="link-btn" onClick={() => setWhere('country')}>Показать всю Россию</button>
        </div>
      )}

      {summary && (
        <div className="card queries-summary">
          <p>{summary}</p>
          <p className="small muted">
            По данным поисковика Google: тема – то, что люди ищут, словами ИИ; число поисков примерное.
            Развлечения, спорт и переходы на сайты не учитываются.
          </p>
        </div>
      )}

      <div className="section-head">
        <h2>О чем беспокоятся жители</h2>
        {active.length > 0 && <span className="small muted section-hint">Нажмите на сферу, чтобы увидеть ее темы</span>}
      </div>
      {moods.error && <div className="empty">Не удалось загрузить запросы: {moods.error}</div>}
      {!moods.error && active.length === 0 && (
        <div className="event-list">
          <div className="empty">
            {moods.loading
              ? 'Загружаем...'
              : data?.pending
                ? 'ИИ еще разбирает собранные запросы. Загляните через несколько минут.'
                : 'За этот период среди частых запросов нет запросов о заботах жителей. Выберите период побольше.'}
          </div>
        </div>
      )}
      {active.length > 0 && (
        <div className="event-list sphere-list">
          {spheres.map((item) => (
            <SphereRow
              key={item.id ?? 'other'}
              item={item}
              max={spheres[0].traffic}
              before={compare ? period.before : null}
              selected={sphere !== null && sphere.id === item.id}
              onSelect={() => setSphere(sphere !== null && sphere.id === item.id ? null : { id: item.id, name: item.name })}
            />
          ))}
        </div>
      )}
      {data?.pending > 0 && (
        <p className="small muted pending-note">
          ИИ еще разбирает {data.pending} {topicsWord(data.pending)}. Обычно это занимает несколько минут.
        </p>
      )}

      <div className="section-head">
        <h2>{sphere ? `Темы: ${sphere.name}` : 'Главные темы'}</h2>
        {sphere && <button type="button" className="chip" onClick={() => setSphere(null)}>Все сферы <Icon name="close" /></button>}
      </div>
      <div className="event-list">
        {list.items.length === 0 && (
          <div className="empty">
            {list.loading ? 'Загружаем...' : list.error ? `Не удалось загрузить запросы: ${list.error}` : 'Запросов нет.'}
          </div>
        )}
        {list.items.map((item) => (
          <QueryRow key={item.id} item={item} region={region} user={user}
                    onHide={() => decide(item, item.decision === 'show' ? null : 'hide',
                      `Запрос «${item.text}» скрыт. Вернуть его можно в разделе «Скрыто».`)} />
        ))}
      </div>

      <div className="section-head">
        <h2>
          Скрыто{data ? `: ${data.hidden}` : ''}
          <span className="small muted heading-note"> развлечения, спорт, переходы на сайты</span>
          {data?.pending > 0 && <span className="small muted heading-note">; еще не разобрано: {data.pending}</span>}
        </h2>
        <button type="button" className="link-btn" aria-expanded={hidden.open}
                onClick={() => setHidden((current) => ({ ...current, open: !current.open }))}>
          {hidden.open ? 'Свернуть' : 'Показать'}
        </button>
      </div>
      {hidden.open && (
        <>
          <p className="small muted">
            Запросы, которые ИИ посчитал не заботами жителей. Если ИИ ошибся, нажмите «Вернуть».
            {!user && ' Чтобы возвращать запросы, войдите в кабинет.'}
          </p>
          <div className="event-list">
            {hidden.items.length === 0 && (
              <div className="empty">{hidden.loading ? 'Загружаем...' : 'Скрытых запросов нет.'}</div>
            )}
            {hidden.items.map((item) => (
              <div className="menu-row" key={item.id}>
                <div className="icon-box small"><Icon name="search" /></div>
                <div>
                  <div className="event-title">«{item.text}»</div>
                  <div className="small muted">{hiddenReason(item)} · {searches(item.traffic)}</div>
                </div>
                {user && item.hidden_reason !== 'pending' && item.hidden_reason !== 'stoplist' && (
                  <button type="button" className="btn"
                          onClick={() => decide(item, item.decision === 'hide' ? null : 'show',
                            `Запрос «${item.text}» возвращен в заботы жителей.`)}>
                    Вернуть
                  </button>
                )}
              </div>
            ))}
          </div>
          <Stoplist user={user} notify={notify} onChange={() => setVersion((current) => current + 1)} />
        </>
      )}
    </>
  );
}

// Сфера жизни строкой: полоска – сколько ищут относительно самой частой сферы
function SphereRow({ item, max, before, selected, onSelect }) {
  const width = max ? Math.max(2, (item.traffic / max) * 100) : 0;
  return (
    <button type="button" className="sphere-row" aria-pressed={selected} onClick={onSelect}>
      <span className="sphere-name">{item.name}</span>
      <span className="sphere-bar" aria-hidden="true"><span style={{ width: `${width}%` }} /></span>
      <span className="sphere-meta">
        {item.queries} {topicsWord(item.queries)} · {searches(item.traffic)}
        {before && <span className="muted"> · {before}: {item.prev_queries}</span>}
      </span>
      {item.worried > 0
        ? <span className="badge orange">тревожных: {item.worried}</span>
        : <span className="sphere-calm small muted">спокойно</span>}
    </button>
  );
}

function QueryRow({ item, region, user, onHide }) {
  const [open, setOpen] = useState(false);
  const [detail, setDetail] = useState(null);
  const concern = CONCERN[item.concern];

  useEffect(() => {
    if (!open || detail) return;
    fetchQuery(item.id, region).then(setDetail).catch(() => setDetail({ related: [], failed: true }));
  }, [open]);

  return (
    <div className="query-row">
      <button type="button" className="query-main" aria-expanded={open} onClick={() => setOpen(!open)}>
        <span className={`icon-box small${concern ? ` ${concern.tone}` : ''}`}><Icon name="search" /></span>
        <span className="query-body">
          <span className="event-title">{queryTitle(item)}</span>
          <span className="small muted">
            {item.sphere ? item.sphere.name : 'Другое'} · искали «{item.text}» · {searches(item.traffic)} · {daysLabel(item)}
          </span>
        </span>
        {concern && <span className={`badge ${concern.tone}`}>{concern.label}</span>}
        <span className="query-arrow"><Icon name={open ? 'chevronUp' : 'chevronDown'} /></span>
      </button>
      {open && (
        <div className="query-details">
          {item.news.length > 0 && (
            <>
              <div className="choice-title">Почему ищут: новости, которые нашел поисковик</div>
              <ul className="query-links">
                {item.news.map((news) => (
                  <li key={news.url}>
                    <a href={news.url} target="_blank" rel="noreferrer">{news.title}</a>
                    {news.source && <span className="small muted"> · {news.source}</span>}
                  </li>
                ))}
              </ul>
            </>
          )}
          <div className="choice-title">Похожие статьи из собранных</div>
          {!detail && <p className="small muted">Ищем...</p>}
          {detail && detail.related.length === 0 && (
            <p className="small muted">{detail.failed ? 'Не удалось загрузить.' : 'Похожих статей среди собранных нет.'}</p>
          )}
          {detail && detail.related.length > 0 && (
            <ul className="query-links">
              {detail.related.map((news) => (
                <li key={news.id}>
                  <Link to={`/event/${news.id}`}>{news.title}</Link>
                  <span className="small muted"> · {news.source}</span>
                </li>
              ))}
            </ul>
          )}
          {user
            ? (
              <button type="button" className="link-btn query-hide" onClick={onHide}>
                {item.decision === 'show' ? 'Вернуть решение ИИ' : 'Это не забота жителей – скрыть'}
              </button>
            )
            : <p className="small muted">Войдите в кабинет, чтобы скрывать лишние запросы.</p>}
        </div>
      )}
    </div>
  );
}

// Слова-фильтры: запросы с ними – переходы на сайты, они скрываются у всех пользователей
function Stoplist({ user, notify, onChange }) {
  const [phrases, setPhrases] = useState([]);
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);

  const load = () => fetchStoplist().then(setPhrases).catch(() => setPhrases([]));
  useEffect(() => { load(); }, []);

  async function add(event) {
    event.preventDefault();
    if (!draft.trim()) return;
    setBusy(true);
    try {
      const added = await addStopPhrase(draft);
      setDraft('');
      notify(`Запросы со словом «${added.phrase}» теперь скрываются.`);
      await load();
      onChange();
    } catch (error) {
      notify(error.message);
    } finally {
      setBusy(false);
    }
  }

  async function remove(phrase) {
    if (!window.confirm(`Убрать слово-фильтр «${phrase.phrase}»? Запросы с ним снова будет разбирать ИИ.`)) return;
    try {
      await deleteStopPhrase(phrase.id);
      await load();
      onChange();
    } catch (error) {
      notify(error.message);
    }
  }

  return (
    <div className="card stoplist">
      <h2 className="h-small">Слова-фильтры</h2>
      <p className="small muted">
        Запрос, в котором есть такое слово или фраза целиком, считается переходом на сайт и скрывается у всех.
      </p>
      <div className="tags">
        {phrases.map((phrase) => (
          user
            ? (
              <button type="button" className="chip" key={phrase.id} onClick={() => remove(phrase)}
                      aria-label={`Убрать слово-фильтр «${phrase.phrase}»`}>
                {phrase.phrase} <Icon name="close" />
              </button>
            )
            : <span className="tag" key={phrase.id}>{phrase.phrase}</span>
        ))}
      </div>
      {user && (
        <form className="stoplist-form" onSubmit={add}>
          <input type="text" value={draft} onChange={(event) => setDraft(event.target.value)}
                 placeholder="Например: кинопоиск" aria-label="Новое слово-фильтр" maxLength={60} />
          <button type="submit" className="btn" disabled={busy || !draft.trim()}>Добавить</button>
        </form>
      )}
    </div>
  );
}

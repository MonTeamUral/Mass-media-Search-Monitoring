import { useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { useApp } from '../AppContext.jsx';
import { useAuth } from '../auth.jsx';
import { track } from '../api/track.js';
import { PERIODS } from '../data.js';
import { fetchDigest, fetchNews, fetchOverview, fetchTopics, formatDate, formatTime, isoDate, useLive } from '../live.jsx';
import { downloadReport } from '../report/download.js';
import DigestCard from '../components/DigestCard.jsx';
import EventList from '../components/EventList.jsx';
import Icon from '../components/Icon.jsx';
import InstallCard from '../components/InstallCard.jsx';
import NewsMap from '../components/NewsMap.jsx';
import ResidentQueries from '../components/ResidentQueries.jsx';

const KEY_EVENTS = 5;
// данные на главной обновляются сами с тем же шагом, с каким идет сбор; проверка – раз в минуту
const AUTO_REFRESH_MS = 15 * 60 * 1000;
const AUTO_REFRESH_CHECK_MS = 60 * 1000;
// в сводку за прошлый день идут самые важные статьи дня, а не все сотни
const ARCHIVE_EVENTS = 30;

// Период сводки: первый и последний день по часам пользователя. Неделя – сегодня и шесть дней до него
function periodRange(id) {
  const daysAgo = (n) => {
    const day = new Date();
    day.setDate(day.getDate() - n);
    return day;
  };
  if (id === 'yesterday') return { from: daysAgo(1), to: daysAgo(1) };
  if (id === 'week') return { from: daysAgo(6), to: daysAgo(0) };
  return { from: daysAgo(0), to: daysAgo(0) };
}
const rangeLabel = ({ from, to }) => (isoDate(from) === isoDate(to) ? formatDate(from) : `${formatDate(from)} - ${formatDate(to)}`);

const EMPTY_OVERVIEW = {
  total: 0, high: 0, important: 0, region: null, task: null, taskEvents: [], keyEvents: [], regionEvents: [], countryEvents: [],
  trends: [], days: [],
  loading: true, error: null,
};
// категории – самые частые темы периода, их выделяет система
const CATEGORIES_LIMIT = 8;
const formatNumber = (value) => value.toLocaleString('ru-RU');
// когда пользователь последний раз открывал главную: по нему считается «новое с прошлого визита»
const LAST_VISIT_KEY = 'msmm.lastVisit';

function readLastVisit() {
  try {
    const value = localStorage.getItem(LAST_VISIT_KEY);
    return value ? new Date(value) : null;
  } catch {
    return null;
  }
}

// приветствие по времени суток: имени пользователя кабинет не знает
function greeting() {
  const hour = new Date().getHours();
  if (hour >= 5 && hour < 12) return 'Доброе утро!';
  if (hour >= 12 && hour < 18) return 'Добрый день!';
  if (hour >= 18 && hour < 23) return 'Добрый вечер!';
  return 'Доброй ночи!';
}

export default function Home() {
  const { notify } = useApp();
  const { user } = useAuth();
  const live = useLive();
  const [periodId, setPeriodId] = useState(PERIODS[0].id);
  // выбранная категория – тема {id, name}; null значит «Все»
  const [category, setCategory] = useState(null);
  const [categories, setCategories] = useState([]);
  // отбор для карты событий: тот же период и тема, приоритет карта выбирает сама
  const mapFilter = useMemo(
    () => ({ ...periodRange(periodId), topicIds: category ? [category.id] : [] }),
    [periodId, category],
  );
  // выводы ИИ за период: тот же отбор, что у карты
  const [digest, setDigest] = useState({ data: null, loading: true, error: null });
  // отбор, по которому получены выводы на экране: при обновлении данных с тем же отбором они не прячутся
  const digestFilter = useRef(null);
  // прошлый визит читается один раз, а запоминается новый: перезагрузка страницы не обнуляет «новое»
  const [lastVisit] = useState(readLastVisit);
  const [sinceVisit, setSinceVisit] = useState(null);
  // какая сводка сейчас готовится к скачиванию: id периода или дата из архива
  const [preparing, setPreparing] = useState(null);
  const trendsRef = useRef(null);
  const period = PERIODS.find((item) => item.id === periodId);
  // счетчики, ключевые события, тенденции и прошлые дни считает сервер (/api/news/overview)
  const [overview, setOverview] = useState(EMPTY_OVERVIEW);

  useEffect(() => {
    if (!live.version) return undefined;
    let cancelled = false;
    setOverview((current) => ({ ...current, loading: true }));
    const topicIds = category ? [category.id] : [];
    fetchOverview({ ...periodRange(periodId), topicIds, key_events: KEY_EVENTS }, live.industries)
      .then((data) => !cancelled && setOverview({ ...data, loading: false, error: null }))
      .catch((error) => !cancelled && setOverview((current) => ({ ...current, loading: false, error: error.message })));
    return () => { cancelled = true; };
  }, [periodId, category, live.version, live.industries]);

  useEffect(() => {
    if (!live.version || user === undefined) return undefined;
    // выводы ИИ – только после входа: модель дорогая, а кабинет может быть открыт в интернет
    if (!user) {
      setDigest({ data: null, loading: false, error: null, locked: true });
      return undefined;
    }
    let cancelled = false;
    const sameFilter = digestFilter.current === mapFilter;
    digestFilter.current = mapFilter;
    setDigest((current) => ({ ...current, loading: !(sameFilter && current.data), locked: false }));
    fetchDigest(mapFilter)
      .then((data) => !cancelled && setDigest({ data, loading: false, error: null }))
      .catch((error) => !cancelled && setDigest({ data: null, loading: false, error: error.message }));
    return () => { cancelled = true; };
  }, [mapFilter, live.version, user]);

  useEffect(() => {
    try { localStorage.setItem(LAST_VISIT_KEY, new Date().toISOString()); } catch { /* без памяти визитов */ }
  }, []);

  // Главную держат открытой весь день: пока вкладка на экране, данные сами обновляются раз в 15 минут,
  // как идет сбор. Вернулись на вкладку позже – обновляются сразу
  const reloadedAt = useRef(Date.now());
  useEffect(() => { reloadedAt.current = Date.now(); }, [live.version]);
  const { reload } = live;
  useEffect(() => {
    const refresh = () => {
      if (document.visibilityState === 'visible' && Date.now() - reloadedAt.current >= AUTO_REFRESH_MS) reload();
    };
    const timer = setInterval(refresh, AUTO_REFRESH_CHECK_MS);
    document.addEventListener('visibilitychange', refresh);
    return () => { clearInterval(timer); document.removeEventListener('visibilitychange', refresh); };
  }, [reload]);

  useEffect(() => {
    if (!live.version || !lastVisit) return undefined;
    let cancelled = false;
    Promise.all([
      fetchNews({ since: lastVisit, limit: 1 }, live.industries),
      fetchNews({ since: lastVisit, minScore: 7, limit: 1 }, live.industries),
    ])
      .then(([all, high]) => !cancelled && setSinceVisit({ total: all.total, high: high.total }))
      .catch(() => !cancelled && setSinceVisit(null));
    return () => { cancelled = true; };
  }, [lastVisit, live.version, live.industries]);

  useEffect(() => {
    if (!live.version) return undefined;
    let cancelled = false;
    fetchTopics({ ...periodRange(periodId), limit: CATEGORIES_LIMIT })
      .then((items) => !cancelled && setCategories(items))
      .catch(() => !cancelled && setCategories([]));
    return () => { cancelled = true; };
  }, [periodId, live.version]);

  // ключевые события по приоритету для меня: в файл сводки; на экране – главное в регионе и по стране
  const keyEvents = overview.keyEvents;
  const regionName = overview.region?.name || 'мой регион';
  // тенденции: темы, по которым за неделю статей больше, чем неделей ранее
  const trends = overview.trends.map((trend) => ({
    id: trend.id, topic: trend.name, title: trend.name, text: 'Тему выделила система по текстам статей.', now: trend.now, before: trend.before,
  }));
  const ARCHIVE = overview.days.map((item) => ({ date: formatDate(item.day), day: item.day, events: item.total, important: item.high }));
  // когда система последний раз собирала новости
  const UPDATED = live.updatedAt
    ? { date: formatDate(live.updatedAt), time: formatTime(live.updatedAt), zone: 'местное время' }
    : { date: '', time: '...', zone: 'загрузка' };
  const error = live.error || overview.error;

  const stats = [
    { to: '/events', icon: 'doc', color: '', label: 'Всего найдено', value: formatNumber(overview.total), hint: `статей ${period.title}` },
    { to: '/events?min=7&score=general', icon: 'spark', color: 'orange', label: 'Важных событий', value: formatNumber(overview.important), hint: 'важность от 7' },
    { to: '/events?min=7&sort=mine', icon: 'user', color: 'red', label: 'Важных для вас', value: formatNumber(overview.high), hint: 'для вас от 7' },
    { icon: 'trend', color: 'green', label: 'Тенденции', value: trends.length, hint: 'выявлено за неделю' },
    { to: '/sources', icon: 'sources', color: 'purple', label: 'Источники', value: live.sources.filter((source) => source.ok).length, hint: 'опрашиваются' },
  ];

  // makeReport собирает содержимое файла; для прошлого дня оно сначала запрашивается с сервера
  async function download(key, makeReport) {
    setPreparing(key);
    try {
      const report = await makeReport();
      await downloadReport({ ...report, updated: `${UPDATED.date}, ${UPDATED.time}` });
      // журнал действий: скачанная сводка и за какой период или день
      track('action', 'pdf_download', { report: key });
      notify(`Сводка сохранена в загрузки: файл «${report.fileName}».`);
    } catch {
      notify('Не удалось подготовить файл сводки. Попробуйте еще раз.');
    }
    setPreparing(null);
  }

  // в файле то же, что на экране: выбранный период и категория
  const downloadPeriod = () => download(period.id, async () => {
    const days = rangeLabel(periodRange(periodId));
    return {
      title: `Сводка ${period.title}`,
      days,
      category: category ? `Тема: ${category.name}` : 'Все темы',
      fileName: `Сводка за ${days}${category ? `, ${category.name}` : ''}.pdf`,
      stats,
      // выводы ИИ: те же, что на экране (backend держит их в кэше), иначе составляются заново
      // выводы ИИ – только после входа; без входа сводка собирается без них
      digest: digest.data || (user ? await fetchDigest(mapFilter).catch(() => null) : null),
      events: keyEvents,
      emptyText: 'В этой категории за выбранный период событий нет.',
      trends,
    };
  });

  const downloadArchive = (item) => download(item.date, async () => {
    const [data, dayDigest] = await Promise.all([
      fetchOverview({ from: item.day, to: item.day, key_events: ARCHIVE_EVENTS }, live.industries),
      user ? fetchDigest({ from: item.day, to: item.day }).catch(() => null) : Promise.resolve(null),
    ]);
    return {
      title: 'Сводка за день',
      days: item.date,
      category: 'Все темы',
      fileName: `Сводка за ${item.date}.pdf`,
      stats: [
        { icon: 'doc', color: '', label: 'Статей за день', value: item.events, hint: 'собрано системой' },
        { icon: 'user', color: 'red', label: 'Важных для вас', value: item.important, hint: 'для вас от 7' },
      ],
      digest: dayDigest,
      events: data.keyEvents,
      emptyText: 'Статей за этот день нет.',
    };
  });

  return (
    <>
      <div className="page-head">
        <div>
          <h1>{greeting()}</h1>
        </div>
        <div className="page-head-side">
          <div className="updated" title="Когда система последний раз собирала новости. Сбор идет каждые 15 минут">
            <strong>{UPDATED.date}</strong>
            Обновлено {UPDATED.time} ({UPDATED.zone})
          </div>
          <button
            className="icon-btn"
            aria-label="Обновить данные"
            title="Обновить данные"
            onClick={async () => {
              const updatedAt = await live.reload();
              notify(updatedAt
                ? `Показаны данные последнего сбора: ${formatTime(updatedAt)}.`
                : 'Не удалось обновить данные. Попробуйте позже.');
            }}
          >
            <Icon name="refresh" />
          </button>
        </div>
      </div>

      {error && <div className="notice offline" role="status">Не удалось загрузить новости: {error}</div>}

      <div className="toolbar">
        <div className="segmented" role="group" aria-label="Период сводки">
          {PERIODS.map((item) => (
            <button aria-pressed={item.id === periodId} onClick={() => setPeriodId(item.id)} key={item.id}>
              {item.label}
            </button>
          ))}
        </div>
        <button className="btn btn-primary" disabled={preparing !== null} onClick={downloadPeriod}>
          <Icon name="download" /> {preparing === period.id ? 'Готовим файл…' : `Скачать сводку ${period.title}`}
        </button>
      </div>

      <div className="pills" role="group" aria-label="Категория">
        <button aria-pressed={!category} onClick={() => setCategory(null)}>Все</button>
        {category && !categories.some((item) => item.id === category.id) && (
          <button aria-pressed onClick={() => setCategory(null)}>{category.name}</button>
        )}
        {categories.map((item) => (
          <button aria-pressed={item.id === category?.id} onClick={() => setCategory(item)} key={item.id}>
            {item.name}
          </button>
        ))}
      </div>

      {sinceVisit && sinceVisit.total > 0 && (
        <div className="notice since-visit" role="status">
          С вашего прошлого визита ({formatDate(lastVisit)}, {formatTime(lastVisit)}) собрано новых статей:
          {' '}{formatNumber(sinceVisit.total)}, из них важных для вас: {formatNumber(sinceVisit.high)}.
          {sinceVisit.high > 0 && <> <Link to="/events?min=7">Смотреть важные</Link></>}
        </div>
      )}

      {/* текущая задача из кабинета: статьи периода, близкие к ней по смыслу */}
      {user && (
        <>
          <div className="section-head">
            <h2>По вашей задаче</h2>
            <Link className="more-link" to="/cabinet">
              {overview.task ? 'Изменить задачу' : 'Указать задачу'} <Icon name="arrowRight" />
            </Link>
          </div>
          {overview.task ? (
            <>
              <p className="small muted task-note">{overview.task}</p>
              <EventList
                events={overview.taskEvents}
                emptyText={overview.loading ? 'Загружаем новости...' : 'За выбранный период статей, близких к задаче, нет.'}
              />
            </>
          ) : (
            <div className="notice">
              Опишите в кабинете, над чем работаете. Здесь появятся новости по вашей задаче, а ассистент и сводка ИИ
              будут ее учитывать.
            </div>
          )}
        </>
      )}

      <div className="home-columns">
        <div>
          <div className="section-head">
            <h2>Главное в регионе: {regionName}</h2>
            {overview.region && (
              <Link className="more-link" to={`/events?region=${overview.region.code}`}>Все <Icon name="arrowRight" /></Link>
            )}
          </div>
          <EventList
            importance="region"
            events={overview.regionEvents}
            emptyText={overview.loading ? 'Загружаем новости...' : 'О вашем регионе за выбранный период статей нет.'}
          />
        </div>
        <div>
          <div className="section-head">
            <h2>Главное по стране</h2>
            <Link className="more-link" to="/events?score=general&min=4&abroad=exclude">Все <Icon name="arrowRight" /></Link>
          </div>
          <EventList
            events={overview.countryEvents}
            emptyText={overview.loading ? 'Загружаем новости...' : 'За выбранный период статей нет. Выберите другую тему или период.'}
          />
        </div>
      </div>

      <div className="section-head">
        <h2>Карта событий</h2>
        {overview.region && <span className="small muted">Ваш регион: {overview.region.name}</span>}
      </div>
      <NewsMap filter={mapFilter} regions={live.regions} myRegion={live.myRegion} />

      {/* выводы ИИ за период: внизу и сворачиваются, чтобы не занимать полэкрана */}
      <DigestCard digest={digest.data} loading={digest.loading} error={digest.error} locked={digest.locked} />

      <div className="stats">
        {stats.map((stat) => {
          const content = (
            <>
              <div className={`icon-box ${stat.color}`}><Icon name={stat.icon} /></div>
              <div>
                <div className="stat-label">{stat.label}</div>
                <div className="stat-value">{stat.value}</div>
                <div className="stat-hint">{stat.hint}</div>
              </div>
            </>
          );
          // у тенденций нет своего раздела: плитка прокручивает к блоку ниже
          return stat.to
            ? <Link className="stat" to={stat.to} key={stat.label}>{content}</Link>
            : <button className="stat" onClick={() => trendsRef.current.scrollIntoView({ behavior: 'smooth' })} key={stat.label}>{content}</button>;
        })}
      </div>

      <ResidentQueries region={live.myRegion} regionName={regionName} version={live.version} />

      <div className="section-head" ref={trendsRef}>
        <h2>Тенденции недели</h2>
      </div>
      <div className="event-list">
        {trends.length === 0 && (
          <div className="empty">
            {overview.loading ? 'Загружаем...' : 'За неделю ни по одной теме статей не стало больше, чем неделей ранее.'}
          </div>
        )}
        {trends.map((trend) => (
          <Link className="menu-row" to={`/events?topic=${trend.id}`} key={trend.id}>
            <div className="icon-box green"><Icon name="trend" /></div>
            <div>
              <div className="event-title">{trend.title}</div>
              <div className="small muted">{trend.text}</div>
              <div className="small trend-growth">
                {trend.now} сообщений за неделю, неделей ранее было {trend.before}
              </div>
            </div>
            <span className="event-arrow"><Icon name="chevronRight" /></span>
          </Link>
        ))}
      </div>

      <div className="section-head">
        <h2>Сводки за прошлые дни</h2>
      </div>
      <div className="event-list">
        {ARCHIVE.map((item) => (
          <div className="menu-row" key={item.date}>
            <div className="icon-box"><Icon name="reports" /></div>
            <div>
              <div className="event-title">{item.date}</div>
              <div className="small muted">Статей: {item.events}, из них с высоким приоритетом: {item.important}</div>
            </div>
            <button className="btn" disabled={preparing !== null} onClick={() => downloadArchive(item)}>
              {preparing === item.date ? 'Готовим файл…' : 'Скачать'}
            </button>
          </div>
        ))}
      </div>

      <InstallCard />
    </>
  );
}

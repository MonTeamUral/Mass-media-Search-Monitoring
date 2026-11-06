import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { useApp } from '../AppContext.jsx';
import { PERIODS, TOPIC_GROUPS } from '../data.js';
import { fetchOverview, formatDate, formatTime, isoDate, useLive } from '../live.jsx';
import { downloadReport } from '../report/download.js';
import EventList from '../components/EventList.jsx';
import Icon from '../components/Icon.jsx';
import InstallCard from '../components/InstallCard.jsx';

const KEY_EVENTS = 5;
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

const EMPTY_OVERVIEW = { total: 0, high: 0, keyEvents: [], trends: [], days: [], loading: true, error: null };
const CATEGORIES = TOPIC_GROUPS.filter((group) => group.category);
const formatNumber = (value) => value.toLocaleString('ru-RU');

export default function Home() {
  const { notify } = useApp();
  const live = useLive();
  const [periodId, setPeriodId] = useState(PERIODS[0].id);
  // выбранная категория; null значит «Все»
  const [category, setCategory] = useState(null);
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
    const topics = category ? category.items : [];
    fetchOverview({ ...periodRange(periodId), topics, key_events: KEY_EVENTS }, live.industries)
      .then((data) => !cancelled && setOverview({ ...data, loading: false, error: null }))
      .catch((error) => !cancelled && setOverview((current) => ({ ...current, loading: false, error: error.message })));
    return () => { cancelled = true; };
  }, [periodId, category, live.version, live.industries]);

  // «Сначала важное»: ключевые события – с высоким приоритетом, внутри приоритета новые выше
  const keyEvents = overview.keyEvents;
  // тенденции: отрасли, по которым за неделю статей больше, чем неделей ранее
  const trends = overview.trends.map((trend) => ({
    topic: trend.industry, title: trend.industry, text: 'Отрасль определила модель ИИ по тексту статей.', now: trend.now, before: trend.before,
  }));
  const ARCHIVE = overview.days.map((item) => ({ date: formatDate(item.day), day: item.day, events: item.total, important: item.high }));
  const UPDATED = live.loadedAt
    ? { date: formatDate(live.loadedAt), time: formatTime(live.loadedAt), zone: 'местное время' }
    : { date: '', time: '...', zone: 'загрузка' };
  const error = live.error || overview.error;

  const stats = [
    { to: '/events', icon: 'doc', color: '', label: 'Всего найдено', value: formatNumber(overview.total), hint: `статей ${period.title}` },
    { to: '/events', icon: 'user', color: 'red', label: 'Важных событий', value: formatNumber(overview.high), hint: 'с высоким приоритетом' },
    { icon: 'trend', color: 'green', label: 'Тенденции', value: trends.length, hint: 'выявлено за неделю' },
    { to: '/sources', icon: 'sources', color: 'purple', label: 'Источники', value: live.sources.filter((source) => source.ok).length, hint: 'опрашиваются' },
  ];

  // makeReport собирает содержимое файла; для прошлого дня оно сначала запрашивается с сервера
  async function download(key, makeReport) {
    setPreparing(key);
    try {
      const report = await makeReport();
      await downloadReport({ ...report, updated: `${UPDATED.date}, ${UPDATED.time}` });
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
      category: category ? `Категория: ${category.category}` : 'Все категории',
      fileName: `Сводка за ${days}${category ? `, ${category.category}` : ''}.pdf`,
      stats,
      events: keyEvents,
      emptyText: 'В этой категории за выбранный период событий нет.',
      trends,
    };
  });

  const downloadArchive = (item) => download(item.date, async () => {
    const data = await fetchOverview({ from: item.day, to: item.day, key_events: ARCHIVE_EVENTS }, live.industries);
    return {
      title: 'Сводка за день',
      days: item.date,
      category: 'Все категории',
      fileName: `Сводка за ${item.date}.pdf`,
      stats: [
        { icon: 'doc', color: '', label: 'Статей за день', value: item.events, hint: 'собрано системой' },
        { icon: 'user', color: 'red', label: 'Важных событий', value: item.important, hint: 'требовали внимания' },
      ],
      events: data.keyEvents,
      emptyText: 'Статей за этот день нет.',
    };
  });

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Добрый день, Иван Сергеевич!</h1>
          <p>Ниже ключевые события и тенденции, отобранные системой мониторинга.</p>
        </div>
        <div className="page-head-side">
          <div className="updated">
            <strong>{UPDATED.date}</strong>
            Обновлено {UPDATED.time} ({UPDATED.zone})
          </div>
          <button
            className="icon-btn"
            aria-label="Обновить данные"
            title="Обновить данные"
            onClick={async () => { await live.reload(); notify(`Данные обновлены в ${formatTime(new Date())}.`); }}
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
        {CATEGORIES.map((item) => (
          <button aria-pressed={item === category} onClick={() => setCategory(item)} key={item.category}>
            {item.category}
          </button>
        ))}
      </div>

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

      <div className="section-head">
        <h2>Ключевые события</h2>
        <Link className="more-link" to="/events">Все события <Icon name="arrowRight" /></Link>
      </div>
      <EventList
        events={keyEvents}
        emptyText={overview.loading ? 'Загружаем новости...' : 'В этой категории за выбранный период статей нет. Выберите другую категорию или период.'}
      />

      <div className="section-head" ref={trendsRef}>
        <h2>Тенденции недели</h2>
      </div>
      <div className="event-list">
        {trends.length === 0 && (
          <div className="empty">
            {overview.loading ? 'Загружаем...' : 'За неделю ни по одной отрасли статей не стало больше, чем неделей ранее.'}
          </div>
        )}
        {trends.map((trend) => (
          <Link className="menu-row" to={`/events?q=${encodeURIComponent(trend.topic)}`} key={trend.topic}>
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

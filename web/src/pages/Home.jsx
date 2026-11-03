import { useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { useApp } from '../AppContext.jsx';
import { PERIODS, TOPIC_GROUPS } from '../data.js';
import { formatDate, formatTime, useLive } from '../live.jsx';
import { matchesTopics } from '../filters.js';
import { downloadReport } from '../report/download.js';
import EventList from '../components/EventList.jsx';
import Icon from '../components/Icon.jsx';
import InstallCard from '../components/InstallCard.jsx';

const KEY_EVENTS = 5;
const PRIORITY_ORDER = { high: 0, medium: 1, low: 2 };
const byPriority = (a, b) => (PRIORITY_ORDER[a.priority] ?? 3) - (PRIORITY_ORDER[b.priority] ?? 3) || byDate(a, b);
// ТЕСТОВАЯ ВЕРСИЯ: приоритета у настоящих новостей пока нет, сначала самые свежие
const byDate = (a, b) => b.publishedAt - a.publishedAt;
const DAY = 24 * 60 * 60 * 1000;

// Тенденции: отрасли, по которым за неделю статей больше, чем неделей ранее
function weeklyTrends(events) {
  const now = Date.now();
  const counts = {};
  for (const event of events) {
    const age = now - event.publishedAt;
    event.topics.forEach((topic) => {
      counts[topic] ??= { now: 0, before: 0 };
      if (age < 7 * DAY) counts[topic].now += 1;
      else if (age < 14 * DAY) counts[topic].before += 1;
    });
  }
  return Object.entries(counts)
    .filter(([, count]) => count.now >= 2 && count.now > count.before)
    .sort((a, b) => b[1].now - a[1].now)
    .map(([topic, count]) => ({ topic, title: topic, text: 'Отрасль определила модель ИИ по тексту статей.', ...count }));
}

// Архив: прошлые дни, за которые есть статьи
function pastDays(events) {
  const today = formatDate(new Date());
  const days = [...new Set(events.map((event) => event.date))].filter((date) => date !== today).slice(0, 3);
  return days.map((date) => {
    const dayEvents = events.filter((event) => event.date === date);
    return { date, events: dayEvents.length, important: dayEvents.filter((event) => event.priority === 'high').length };
  });
}
const CATEGORIES = TOPIC_GROUPS.filter((group) => group.category);
const formatNumber = (value) => value.toLocaleString('ru-RU');

export default function Home() {
  const { notify, dismissed } = useApp();
  const live = useLive();
  const EVENTS = live.events;
  const [periodId, setPeriodId] = useState(PERIODS[0].id);
  // выбранная категория; null значит «Все»
  const [category, setCategory] = useState(null);
  // какая сводка сейчас готовится к скачиванию: id периода или дата из архива
  const [preparing, setPreparing] = useState(null);
  const trendsRef = useRef(null);
  const period = PERIODS.find((item) => item.id === periodId);

  const topics = category ? category.items : [];
  const trends = weeklyTrends(EVENTS).filter((trend) => !category || matchesTopics({ title: trend.topic, summary: '', topics: [] }, topics));
  const ARCHIVE = pastDays(EVENTS);
  const UPDATED = live.loadedAt
    ? { date: formatDate(live.loadedAt), time: formatTime(live.loadedAt), zone: 'местное время' }
    : { date: '', time: '...', zone: 'загрузка' };

  // события, отмеченные сотрудником как неважные, в сводку не попадают
  const periodEvents = EVENTS
    .filter((event) => !period.dates || period.dates.includes(event.date))
    .filter((event) => !dismissed.includes(event.id) && matchesTopics(event, topics))
    .sort(byDate);
  // «Сначала важное»: ключевые события – с высоким приоритетом, внутри приоритета новые выше
  const keyEvents = [...periodEvents].sort(byPriority).slice(0, KEY_EVENTS);

  const stats = [
    { to: '/events', icon: 'doc', color: '', label: 'Всего найдено', value: formatNumber(periodEvents.length), hint: `статей ${period.title}` },
    { to: '/events', icon: 'user', color: 'red', label: 'Важных событий', value: periodEvents.filter((event) => event.priority === 'high').length, hint: 'с высоким приоритетом' },
    { icon: 'trend', color: 'green', label: 'Тенденции', value: trends.length, hint: 'выявлено за неделю' },
    { to: '/sources', icon: 'sources', color: 'purple', label: 'Источники', value: live.sources.filter((source) => source.ok).length, hint: 'опрашиваются' },
  ];

  async function download(key, report) {
    setPreparing(key);
    try {
      await downloadReport({ ...report, updated: `${UPDATED.date}, ${UPDATED.time}` });
      notify(`Сводка сохранена в загрузки: файл «${report.fileName}».`);
    } catch {
      notify('Не удалось подготовить файл сводки. Попробуйте ещё раз.');
    }
    setPreparing(null);
  }

  // в файле то же, что на экране: выбранный период и категория
  const downloadPeriod = () => download(period.id, {
    title: `Сводка ${period.title}`,
    days: period.days,
    category: category ? `Категория: ${category.category}` : 'Все категории',
    fileName: `Сводка за ${period.days}${category ? `, ${category.category}` : ''}.pdf`,
    stats,
    events: keyEvents,
    emptyText: 'В этой категории за выбранный период событий нет.',
    trends,
  });

  const downloadArchive = (item) => download(item.date, {
    title: 'Сводка за день',
    days: item.date,
    category: 'Все категории',
    fileName: `Сводка за ${item.date}.pdf`,
    stats: [
      { icon: 'doc', color: '', label: 'Событий в сводке', value: item.events, hint: 'отобрано системой' },
      { icon: 'user', color: 'red', label: 'Важных событий', value: item.important, hint: 'требовали внимания' },
    ],
    events: EVENTS.filter((event) => event.date === item.date && !dismissed.includes(event.id)).sort(byDate),
    emptyText: 'Статей за этот день нет.',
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

      {live.error && <div className="notice offline" role="status">Не удалось загрузить новости: {live.error}</div>}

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
        emptyText={live.loading ? 'Загружаем новости...' : 'В этой категории за выбранный период статей нет. Выберите другую категорию или период.'}
      />

      <div className="section-head" ref={trendsRef}>
        <h2>Тенденции недели</h2>
      </div>
      <div className="event-list">
        {trends.length === 0 && <div className="empty">Тенденции считаются по отраслям статей. Отрасли определяет GigaChat, ключ ещё не подключён.</div>}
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

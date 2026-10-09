import { useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { useApp } from '../AppContext.jsx';
import { ARCHIVE, EVENTS, PERIODS, TOPIC_GROUPS, TRENDS, UPDATED, nowWithZone } from '../data.js';
import { matchesTopics } from '../filters.js';
import { downloadReport } from '../report/download.js';
import EventList from '../components/EventList.jsx';
import Icon from '../components/Icon.jsx';
import InstallCard from '../components/InstallCard.jsx';

const KEY_EVENTS = 5;
const PRIORITY_ORDER = { high: 0, medium: 1, low: 2 };
const byPriority = (a, b) => PRIORITY_ORDER[a.priority] - PRIORITY_ORDER[b.priority];
const CATEGORIES = TOPIC_GROUPS.filter((group) => group.category);
const formatNumber = (value) => value.toLocaleString('ru-RU');

export default function Home() {
  const { notify, dismissed } = useApp();
  const [periodId, setPeriodId] = useState(PERIODS[0].id);
  // выбранная категория; null значит «Все»
  const [category, setCategory] = useState(null);
  // какая сводка сейчас готовится к скачиванию: id периода или дата из архива
  const [preparing, setPreparing] = useState(null);
  const trendsRef = useRef(null);
  const period = PERIODS.find((item) => item.id === periodId);

  // числа в макете условные: для категории берём её долю от общего количества
  const share = category ? category.share : 1;
  const count = (value) => Math.round(value * share);
  const topics = category ? category.items : [];
  const trends = TRENDS.filter((trend) => !category || category.items.includes(trend.topic));

  // сначала самые важные; события, отмеченные сотрудником как неважные, в сводку не попадают
  const keyEvents = EVENTS
    .filter((event) => !period.dates || period.dates.includes(event.date))
    .filter((event) => !dismissed.includes(event.id) && matchesTopics(event, topics))
    .sort(byPriority)
    .slice(0, KEY_EVENTS);

  const stats = [
    { to: '/events', icon: 'doc', color: '', label: 'Всего найдено', value: formatNumber(count(period.total)), hint: `сообщений ${period.title}` },
    { to: '/events?priority=high', icon: 'user', color: 'red', label: 'Важных событий', value: count(period.important), hint: 'требуют внимания' },
    { icon: 'trend', color: 'green', label: 'Тенденции', value: trends.length, hint: 'выявлено за неделю' },
    { to: '/events?type=tender', icon: 'tender', color: 'purple', label: 'Тендеры', value: count(period.tenders), hint: category ? 'в этой категории' : 'по всем темам' },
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
    events: EVENTS.filter((event) => event.date === item.date && !dismissed.includes(event.id)).sort(byPriority),
    emptyText: 'В демонстрационных данных событий за этот день нет.',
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
            onClick={() => notify(`Данные обновлены в ${nowWithZone()}. Новых событий нет.`)}
          >
            <Icon name="refresh" />
          </button>
        </div>
      </div>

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
        emptyText="В этой категории за выбранный период событий нет. Выберите другую категорию или период."
      />

      <div className="section-head" ref={trendsRef}>
        <h2>Тенденции недели</h2>
      </div>
      <div className="event-list">
        {trends.length === 0 && <div className="empty">В этой категории заметных тенденций за неделю нет.</div>}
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
              <div className="small muted">Событий: {item.events}, из них важных: {item.important}</div>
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

import { useEffect, useMemo, useState } from 'react';
import { useRemembered } from '../remember.js';
import { PERIODS, periodRange } from '../data.js';
import { fetchTopics, useLive } from '../live.jsx';
import NewsMap from '../components/NewsMap.jsx';

// Карта событий – отдельный раздел: на главной она занимала полэкрана между новостями и выводами ИИ.
// Отбор как на главной: период и тема; важность и «для вас или для страны» карта выбирает сама
const TOPICS_LIMIT = 8;

export default function MapPage() {
  const live = useLive();
  const [periodId, setPeriodId] = useRemembered('map.period', PERIODS[0].id);
  // тема {id, name}; null – все
  const [topic, setTopic] = useRemembered('map.topic', null);
  const [topics, setTopics] = useState([]);
  const filter = useMemo(
    () => ({ ...periodRange(periodId), topicIds: topic ? [topic.id] : [] }),
    [periodId, topic],
  );
  const regionName = live.regionNames[live.myRegion];

  useEffect(() => {
    if (!live.version) return undefined;
    let cancelled = false;
    fetchTopics({ ...periodRange(periodId), limit: TOPICS_LIMIT })
      .then((items) => !cancelled && setTopics(items))
      .catch(() => !cancelled && setTopics([]));
    return () => { cancelled = true; };
  }, [periodId, live.version]);

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Карта событий</h1>
          <p>
            О каких регионах пишут: на карте статьи с указанием места.
            {regionName && ` Ваш регион – ${regionName}.`}
          </p>
        </div>
      </div>

      <div className="toolbar">
        <div className="segmented" role="group" aria-label="Период">
          {PERIODS.map((item) => (
            <button type="button" aria-pressed={item.id === periodId} onClick={() => setPeriodId(item.id)} key={item.id}>
              {item.label}
            </button>
          ))}
        </div>
      </div>

      <div className="pills" role="group" aria-label="Тема">
        <button type="button" aria-pressed={!topic} onClick={() => setTopic(null)}>Все</button>
        {topic && !topics.some((item) => item.id === topic.id) && (
          <button type="button" aria-pressed onClick={() => setTopic(null)}>{topic.name}</button>
        )}
        {topics.map((item) => (
          <button type="button" aria-pressed={item.id === topic?.id} onClick={() => setTopic(item)} key={item.id}>
            {item.name}
          </button>
        ))}
      </div>

      <NewsMap filter={filter} regions={live.regions} myRegion={live.myRegion} />
    </>
  );
}

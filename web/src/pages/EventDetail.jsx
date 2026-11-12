import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { api } from '../api/client.js';
import { FACTOR_LABELS, TASK_MATCH_MIN, toEvent, useLive } from '../live.jsx';
import { ABROAD_LABELS, ForYouBadge, ImportanceBadge } from '../components/EventList.jsx';
import Icon from '../components/Icon.jsx';
import BackLink from '../components/BackLink.jsx';
import RemoteImage from '../components/RemoteImage.jsx';
import ArticleBody, { hasImages } from '../components/ArticleBody.jsx';

// почему статья важна именно вам: задача, регион и сфера из кабинета
function forYouText(event, regionNames) {
  const parts = [];
  if (event.taskMatch !== null) {
    if (event.taskMatch >= TASK_MATCH_MIN) parts.push('по вашей задаче');
    else if (event.taskMatch >= 0.3) parts.push('близко к вашей задаче');
  }
  if (event.myRegion) parts.push(`о вашем регионе (${event.regions.map((code) => regionNames[code] || code).join(', ')})`);
  if (event.mySphere) parts.push('из вашей сферы');
  const head = `Насколько статья нужна именно вам, ${event.myScore ?? '–'} из 10`;
  if (parts.length) return `${head}: ${parts.join(', ')}, с поправкой на важность.`;
  if (event.taskMatch === null) return `${head}. Задача в кабинете не указана, поэтому учитываются только регион и сфера.`;
  return `${head}: с вашей задачей, регионом и сферой не связана.`;
}

// надежность источника рядом с его названием
const SOURCE_TRUST = { official: 'официальный источник', media: 'СМИ', other: 'прочий источник' };

// почему у статьи еще нет выжимки: по статусу обработки (news.status)
const NO_SUMMARY = {
  new: 'Статья ждет обработки ИИ, выжимка появится в течение часа.',
  processing: 'ИИ сейчас составляет выжимку, она появится в течение нескольких минут.',
  // обработана, но без выжимки: модель отказалась отвечать (ai-worker пишет причину в last_error)
  indexed: 'ИИ не составил выжимку: модель не отвечает на эту тему. Чаще всего так бывает со статьями '
    + 'на политические и военные темы. Статья все равно есть в поиске.',
  failed: 'ИИ пока не обработал статью из-за сбоя, система попробует еще раз.',
  skipped: 'Текст статьи слишком короткий, выжимка для него не нужна.',
};

// статья целиком и похожие по смыслу из backend (/api/news/:id)
export default function EventDetail() {
  const { id } = useParams();
  const { industries, regionNames } = useLive();
  const [state, setState] = useState({ loading: true, event: null, content: '', related: [] });

  useEffect(() => {
    let cancelled = false;
    setState({ loading: true, event: null, content: '', related: [] });
    api(`/news/${id}`)
      .then((item) => {
        if (cancelled) return;
        setState({
          loading: false,
          event: toEvent(item, industries),
          content: item.content,
          // тело статьи с разметкой, картинками и видео; null – есть только текст
          contentHtml: item.content_html,
          related: item.similar.map((similar) => toEvent({ ...similar, url: item.url }, industries)),
          // страница, которую скачал collector (Garage). Сайт мог ее изменить или удалить
          hasOriginal: item.has_original,
        });
      })
      .catch(() => !cancelled && setState({ loading: false, event: null, content: '', related: [] }));
    return () => { cancelled = true; };
  }, [id, industries]);

  const { event, content, contentHtml, related, hasOriginal } = state;

  if (!event) {
    return (
      <>
        <BackLink fallback="/events" fallbackLabel="К списку событий" />
        <div className="card">{state.loading ? 'Загружаем статью...' : 'Статья не найдена.'}</div>
      </>
    );
  }

  return (
    <>
      <BackLink fallback="/events" fallbackLabel="К списку событий" />
      <div className="detail">
        <div>
          <h1>{event.title}</h1>
          <div className="detail-meta">
            <span className="source-mark" aria-hidden="true">{event.source.slice(0, 2).toUpperCase()}</span>
            <span>
              {event.source}
              {SOURCE_TRUST[event.sourceTrust] && ` (${SOURCE_TRUST[event.sourceTrust]})`}
            </span>
            <span aria-hidden="true">·</span>
            <span>{event.date}, {event.time}</span>
            <span aria-hidden="true">·</span>
            <a href={event.url} target="_blank" rel="noopener noreferrer">https://{event.link}</a>
          </div>
          <div className="tags large">
            {event.abroad && ABROAD_LABELS[event.abroad] && <span className="tag tag-abroad">{ABROAD_LABELS[event.abroad]}</span>}
            {event.topicRefs.map((topic) => (
              <Link className="tag" to={`/events?topic=${topic.id}`} key={topic.id}>{topic.name}</Link>
            ))}
          </div>
          {!hasImages(contentHtml) && <RemoteImage src={event.image} className="article-image" />}

          <div className="card">
            <h2 className="h-small">Краткое содержание</h2>
            {event.hasSummary ? <p>{event.summary}</p> : (
              <p className="muted">{NO_SUMMARY[event.status] || NO_SUMMARY.new} Ниже текст статьи, собранный с сайта.</p>
            )}
            {event.hasSummary && event.summaryCheck === 'ok' && (
              <p className="summary-check">
                <span className="priority priority-low">Выжимка сверена со статьей</span>
                <span className="small muted">Все цифры и факты выжимки есть в тексте статьи.</span>
              </p>
            )}
            {event.hasSummary && event.summaryCheck === 'issues' && (
              <div className="summary-check">
                <span className="priority priority-high">Выжимка расходится со статьей</span>
                <span className="small muted">Сверьтесь с текстом статьи ниже. Проверка нашла:</span>
                <ul className="small">
                  {event.summaryIssues.map((issue) => <li key={issue}>{issue}</li>)}
                </ul>
              </div>
            )}

            {event.why.length > 0 && (
              <div className="why">
                <div className="icon-round"><Icon name="shield" /></div>
                <div>
                  <h2>Почему важно</h2>
                  <ul>
                    {event.why.map((reason) => <li key={reason}>{reason}</li>)}
                  </ul>
                </div>
              </div>
            )}
          </div>

          <div className="card">
            <h2 className="h-small">Текст статьи</h2>
            {contentHtml
              ? <ArticleBody html={contentHtml} />
              : content.split(/\n{2,}/).map((paragraph, index) => <p className="article-paragraph" key={index}>{paragraph}</p>)}
          </div>

          <div className="btn-row">
            <a className="btn btn-primary" href={event.url} target="_blank" rel="noopener noreferrer">
              Открыть первоисточник <Icon name="external" />
            </a>
            {hasOriginal && (
              <a className="btn" href={`/api/news/${event.id}/original`} target="_blank" rel="noopener noreferrer">
                Сохраненный оригинал <Icon name="external" />
              </a>
            )}
            <Link className="btn" to={`/assistant?article=${event.id}`}>
              <Icon name="assistant" /> Спросить ассистента
            </Link>
          </div>
        </div>

        <div>
          <div className="card">
            <div className="score-block">
              <ForYouBadge event={event} />
              <p className="small muted factors">{forYouText(event, regionNames)}</p>
            </div>
            <div className="score-block">
              <ImportanceBadge event={event} />
              {event.score ? (
                <p className="small muted factors">
                  Насколько значимо само событие, одна для всех: {event.score} из 10 для страны
                  {event.localScore && event.localScore !== event.score ? `, ${event.localScore} для регионов статьи` : ''}.
                  {event.coverage > 1 && ` О событии написали изданий: ${event.coverage}.`}
                  {event.decision && ` Решение властей: «${event.decision}».`}
                  {event.factors.length > 0 && ` Учитывает: ${event.factors
                    .filter((factor) => factor !== 'coverage')
                    .map((factor) => FACTOR_LABELS[factor] || factor).join(', ')}.`}
                </p>
              ) : (
                <p className="small muted factors">Важность еще не посчитана: модель не разметила статью.</p>
              )}
            </div>
            {event.regions.length > 0 && (
              <p className="small muted factors">
                Регионы: {event.regions.map((code) => regionNames[code] || code).join(', ')}.
              </p>
            )}
            {event.industries.length > 0 && (
              <p className="small muted factors">Сферы: {event.industries.join(', ')}.</p>
            )}
            <h2 className="h-small">Похожие по смыслу</h2>
            {related.length === 0 && <p className="muted">Похожих статей пока нет.</p>}
            <ul className="side-list">
              {related.map((item) => (
                <li key={item.id}>
                  <Link to={`/event/${item.id}`}>
                    <div className="icon-box small"><Icon name="doc" /></div>
                    <div>
                      {item.title}
                      <div className="small muted">{item.date}, {item.time} · {item.source}</div>
                    </div>
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        </div>
      </div>
    </>
  );
}

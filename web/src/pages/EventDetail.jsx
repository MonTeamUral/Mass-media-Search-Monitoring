import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { api } from '../api/client.js';
import { FACTOR_LABELS, toEvent, useLive } from '../live.jsx';
import { ABROAD_LABELS, PriorityBadge } from '../components/EventList.jsx';
import Icon from '../components/Icon.jsx';
import RemoteImage from '../components/RemoteImage.jsx';
import ArticleBody, { hasImages } from '../components/ArticleBody.jsx';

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
        <Link className="back-link" to="/events"><Icon name="arrowLeft" /> Назад к списку</Link>
        <div className="card">{state.loading ? 'Загружаем статью...' : 'Статья не найдена.'}</div>
      </>
    );
  }

  return (
    <>
      <Link className="back-link" to="/events"><Icon name="arrowLeft" /> Назад к списку</Link>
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
            <div className="side-head"><PriorityBadge score={event.myScore} general={event.score} /></div>
            {event.score && (
              <p className="small muted factors">
                {event.myScore !== event.score
                  ? `Приоритет для вас ${event.myScore} из 10: статья о вашем регионе. Для всех ${event.score} из 10.`
                  : `Приоритет ${event.score} из 10.`}
              </p>
            )}
            {event.factors.length > 0 && (
              <p className="small muted factors">
                Приоритет учитывает: {event.factors.map((factor) => FACTOR_LABELS[factor] || factor).join(', ')}.
              </p>
            )}
            {event.regions.length > 0 && (
              <p className="small muted factors">
                Регионы: {event.regions.map((code) => regionNames[code] || code).join(', ')}.
              </p>
            )}
            {event.industries.length > 0 && (
              <p className="small muted factors">Отрасли: {event.industries.join(', ')}.</p>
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

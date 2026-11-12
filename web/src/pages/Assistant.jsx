import { Fragment, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useApp } from '../AppContext.jsx';
import { useAuth } from '../auth.jsx';
import { api } from '../api/client.js';
import { streamChat } from '../api/chat.js';
import { fetchNews, fetchTopics, formatDate, formatTime, useLive } from '../live.jsx';
import ChatList from '../components/ChatList.jsx';
import Icon from '../components/Icon.jsx';

// Ассистент находит статьи по смыслу и отвечает по ним, а если
// в статьях нет ответа, ищет в интернете; про одну статью можно расспросить отдельно, тогда модель видит её целиком.
// Разговоров может быть много, как вкладок в ChatGPT: к любому можно вернуться.
// Подсказки для начала разговора берутся из данных за последние дни: самые важные статьи (подсказка сразу
// отмечает статью), растущие темы и мой регион. Если в кабинете указана текущая задача, первая подсказка – о ней:
// ассистент знает задачу и на вопрос о ней подбирает статьи по ее тексту
const SUGGEST_DAYS = 3;
const SUGGESTIONS = 4;
const SHORT_TITLE = 70;

const shorten = (title) => (title.length > SHORT_TITLE ? `${title.slice(0, SHORT_TITLE).trimEnd()}…` : title);

function daysAgo(n) {
  const day = new Date();
  day.setDate(day.getDate() - n);
  return day;
}

async function loadSuggestions(regionName) {
  const range = { from: daysAgo(SUGGEST_DAYS - 1), to: daysAgo(0) };
  const [important, topics] = await Promise.all([
    fetchNews({ ...range, minScore: 7, limit: 2 }).then((page) => page.events).catch(() => []),
    fetchTopics({ ...range, limit: 1 }).catch(() => []),
  ]);
  const items = important.map((event) => ({
    key: `article-${event.id}`,
    icon: 'doc',
    text: `Чем важна новость «${shorten(event.title)}»?`,
    hint: `${event.source}, ${event.shortDate}`,
    articles: [{ id: event.id, title: event.title }],
  }));
  topics.forEach((topic) => items.push({
    key: `topic-${topic.id}`, icon: 'trend', text: `Что нового по теме «${topic.name}»?`, hint: `статей за ${SUGGEST_DAYS} дня: ${topic.count}`,
  }));
  if (regionName) {
    items.push({ key: 'region', icon: 'home', text: `Что важного произошло в регионе: ${regionName}?`, hint: 'по статьям последних дней' });
  }
  return items.slice(0, SUGGESTIONS);
}

// Подсказки для разговора о статье (кнопка «Спросить ассистента» в карточке): по ее месту, отрасли и моей задаче.
// Ассистент видит статью целиком, поэтому вопросы – о ней
function articleSuggestions(article, { regionName, task, industries }) {
  const items = [];
  if (task) items.push({ key: 'a-task', icon: 'spark', text: 'Как это связано с моей задачей?', hint: shorten(task) });
  items.push({ key: 'a-short', icon: 'doc', text: 'Коротко: что произошло и что здесь главное?', hint: 'по тексту статьи' });
  if (regionName) {
    let text = `Как это отразится на регионе: ${regionName}?`;
    if (article.my_region) text = `Что это значит для региона: ${regionName}?`;
    else if (article.regions?.length) text = `Касается ли это региона: ${regionName}?`;
    items.push({ key: 'a-region', icon: 'home', text, hint: article.my_region ? 'статья о вашем регионе' : 'ваш регион' });
  }
  if (article.abroad === 'only' || article.abroad === 'affects_russia') {
    items.push({ key: 'a-russia', icon: 'trend', text: 'Как это может отразиться на России?', hint: 'событие за рубежом' });
  }
  // «Прочее» – не отрасль: о ней не спрашиваем
  const industry = (article.industry_codes || []).filter((code) => code !== 'other').map((code) => industries[code]).find(Boolean);
  if (industry) {
    items.push({ key: 'a-industry', icon: 'trend', text: `Что это значит для отрасли «${industry}»?`, hint: 'отрасль статьи' });
  }
  items.push({ key: 'a-effects', icon: 'user', text: 'Кого это коснется и какие могут быть последствия?', hint: 'для жителей и бизнеса' });
  return items.slice(0, SUGGESTIONS);
}

const currentTime = () => formatTime(new Date());

// Отметить статью в вопросе (#30, п.7): «@» и слова в поле или кнопка-скрепка открывают список статей
const MAX_MARKED = 3;
const MENTION_RESULTS = 6;
const MENTION_PAUSE = 250;
// наибольшая высота списка статей и отступ от края экрана
const MENTION_HEIGHT = 320;
const MENTION_GAP = 16;
// «@» в начале строки или после пробела и слова за ним до курсора
const MENTION = /(?:^|\s)@([^@\n]{0,40})$/;

// надежность страницы из интернета (backend/app/services/web_search.py)
// other бывает только в старых разговорах: теперь незнакомые сайты в ответ не попадают
const WEB_TRUST = {
  official: 'официальный сайт', media: 'СМИ', reference: 'справочный сайт', other: 'прочий сайт, не проверен',
};

// Ссылки [1], [2] в тексте ведут на статьи-источники или на страницы из интернета, **жирный** выделяется
function Cite({ n, source }) {
  if (source.url) {
    return (
      <a className="cite" href={source.url} target="_blank" rel="noopener noreferrer"
         title={`${source.title} (${source.source})`}>[{n}]</a>
    );
  }
  return <Link className="cite" to={`/event/${source.id}`} title={source.title}>[{n}]</Link>;
}

// модель пишет ссылки и по одной, [1], и списком, [1, 3]
function Inline({ text, sources }) {
  const parts = text.split(/(\[\d+(?:,\s*\d+)*\]|\*\*[^*]+\*\*)/g);
  return parts.map((part, index) => {
    const cite = part.match(/^\[(\d+(?:,\s*\d+)*)\]$/);
    const numbers = cite ? cite[1].split(/,\s*/).map(Number) : [];
    if (numbers.length && numbers.every((n) => sources[n - 1])) {
      return <Fragment key={index}>{numbers.map((n) => <Cite n={n} source={sources[n - 1]} key={n} />)}</Fragment>;
    }
    if (/^\*\*[^*]+\*\*$/.test(part)) return <strong key={index}>{part.slice(2, -2)}</strong>;
    return <Fragment key={index}>{part}</Fragment>;
  });
}

// Модель пишет абзацами и списками: «1. …» и «- …»
function Answer({ text, sources }) {
  const blocks = text.split(/\n{2,}/).filter((block) => block.trim());
  return blocks.map((block, index) => {
    const lines = block.split('\n').filter((line) => line.trim());
    const numbered = lines.every((line) => /^\d+\.\s/.test(line.trim()));
    const bulleted = lines.every((line) => /^[-*•]\s/.test(line.trim()));
    if (numbered || bulleted) {
      const Tag = numbered ? 'ol' : 'ul';
      // модель часто пишет пункты через пустую строку: номер первого пункта сохраняет нумерацию
      const start = numbered ? Number(lines[0].trim().match(/^(\d+)\./)[1]) : undefined;
      return (
        <Tag key={index} start={start}>
          {lines.map((line, i) => (
            <li key={i}><Inline text={line.trim().replace(/^(\d+\.|[-*•])\s+/, '')} sources={sources} /></li>
          ))}
        </Tag>
      );
    }
    return <p key={index}><Inline text={block} sources={sources} /></p>;
  });
}

export default function Assistant() {
  const { chat } = useApp();
  // вопросы ИИ – только после входа; undefined – вход еще проверяется
  const { user } = useAuth();
  const live = useLive();
  // подсказки, что спросить, для пустого разговора; null – еще загружаются (на их месте заглушки той же высоты)
  const [suggestions, setSuggestions] = useState(null);
  const form = useRef(null);
  // список статей по «@» открывается туда, где больше места, и не выше этого места
  const [mentionPlace, setMentionPlace] = useState({ below: false, height: MENTION_HEIGHT });
  const { active, chats, busyId, setBusyId, selectChat, startChat, updateChat } = chat;
  const [params, setParams] = useSearchParams();
  const [article, setArticle] = useState(null);
  const [text, setText] = useState('');
  // статьи, отмеченные для следующего вопроса: [{id, title}]
  const [marked, setMarked] = useState([]);
  // открытый список статей: где стоит «@» в тексте и что набрано после него; найденное и выбранная строка
  const [mention, setMention] = useState(null);
  const [found, setFound] = useState([]);
  const [foundIndex, setFoundIndex] = useState(0);
  // на телефоне список разговоров открывается поверх страницы
  const [listOpen, setListOpen] = useState(false);
  const bottom = useRef(null);
  const field = useRef(null);
  const busy = busyId !== null;
  const messages = active.messages;

  // из карточки статьи (/assistant?article=12) начинается новый разговор об этой статье.
  // Адрес без ?article роутер применяет не сразу, а эффект срабатывает на каждое изменение разговоров
  // (от них зависит startChat). Без отметки «уже обработано» он трогал разговор снова и снова,
  // страница зацикливалась, и диалог появлялся только после перезагрузки.
  const handledArticle = useRef(null);
  useEffect(() => {
    const fromCard = params.get('article');
    if (fromCard === handledArticle.current) return;
    handledArticle.current = fromCard;
    if (!fromCard) return;
    startChat(Number(fromCard));
    setParams({}, { replace: true });
  }, [params, setParams, startChat]);

  // О какой статье разговор: заголовок для плашки и подсказки по ней. Ответ на устаревший запрос отбрасывается:
  // если до перехода из карточки был открыт пустой разговор о другой статье, она грузилась одновременно с новой,
  // приходила позже и затирала ее – подсказки ждали не ту статью и висели заглушками.
  // failed – статью не удалось загрузить: подсказки все равно показываются, общие
  const [articleLoad, setArticleLoad] = useState({ id: null, failed: false });
  useEffect(() => {
    const id = active.articleId;
    setArticle(null);
    setArticleLoad({ id: null, failed: false });
    if (!id) return undefined;
    let cancelled = false;
    api(`/news/${id}`)
      .then((data) => { if (!cancelled) { setArticle(data); setArticleLoad({ id, failed: false }); } })
      .catch(() => !cancelled && setArticleLoad({ id, failed: true }));
    return () => { cancelled = true; };
  }, [active.articleId]);

  useEffect(() => { bottom.current?.scrollIntoView({ block: 'end' }); }, [messages, active.id]);

  // поле растет вместе с текстом; выше max-height из styles.css появляется прокрутка
  useLayoutEffect(() => {
    const element = field.current;
    if (!element) return;
    element.style.height = 'auto';
    element.style.height = `${element.scrollHeight}px`;
  }, [text]);

  const regionName = live.regionNames[live.myRegion];
  useEffect(() => {
    if (!live.version) return undefined;
    let cancelled = false;
    loadSuggestions(regionName).then((items) => !cancelled && setSuggestions(items));
    return () => { cancelled = true; };
  }, [live.version, regionName]);

  // текущая задача из кабинета: null – еще не загружена или вход не выполнен, '' – не указана
  const [task, setTask] = useState(null);
  useEffect(() => {
    if (!user) return undefined;
    let cancelled = false;
    api('/focus').then((focus) => !cancelled && setTask(focus.task_text || '')).catch(() => !cancelled && setTask(''));
    return () => { cancelled = true; };
  }, [user, live.version]);
  // Подсказки показываются, когда готово все, от чего они зависят: иначе карточки появлялись по одной и сдвигали
  // поле ввода. Разговор о статье – подсказки по ней, иначе по свежим статьям и задаче
  const articleReady = articleLoad.id !== null && articleLoad.id === active.articleId;
  let shownSuggestions = null;
  if (active.articleId) {
    shownSuggestions = articleReady
      ? articleSuggestions(article || {}, { regionName, task, industries: live.industries }) : null;
  } else if (suggestions !== null && (!user || task !== null)) {
    shownSuggestions = task
      ? [{ key: 'task', icon: 'spark', text: 'Что нового по моей задаче?', hint: shorten(task) }, ...suggestions].slice(0, SUGGESTIONS)
      : suggestions;
  }
  if (active.articleId && user && task === null) shownSuggestions = null;

  // сторона и высота списка «@» по месту над полем и под ним: иначе он уходит за край экрана
  useLayoutEffect(() => {
    if (!mention || !form.current) return;
    const rect = form.current.getBoundingClientRect();
    const above = rect.top - MENTION_GAP;
    const below = window.innerHeight - rect.bottom - MENTION_GAP;
    setMentionPlace({ below: below > above, height: Math.min(MENTION_HEIGHT, Math.max(above, below)) });
  }, [mention !== null]);

  // статьи для списка «@»: по словам после «@», без слов – самые свежие
  useEffect(() => {
    if (!mention) { setFound([]); return undefined; }
    let cancelled = false;
    const timer = setTimeout(() => {
      fetchNews({ q: mention.query, limit: MENTION_RESULTS })
        .then((page) => { if (!cancelled) { setFound(page.events); setFoundIndex(0); } })
        .catch(() => !cancelled && setFound([]));
    }, MENTION_PAUSE);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [mention?.query, mention !== null]);

  function onTextChange(event) {
    const value = event.target.value;
    setText(value);
    const before = value.slice(0, event.target.selectionStart);
    const match = before.match(MENTION);
    setMention(match && marked.length < MAX_MARKED
      ? { start: before.length - match[1].length - 1, end: before.length, query: match[1].trim() } : null);
  }

  // скрепка: ставит «@» у курсора и открывает список, как если бы его набрали
  function openMention() {
    const element = field.current;
    const caret = element ? element.selectionStart : text.length;
    const prefix = caret > 0 && !/\s$/.test(text.slice(0, caret)) ? ' @' : '@';
    const value = text.slice(0, caret) + prefix + text.slice(caret);
    const start = caret + prefix.length - 1;
    setText(value);
    setMention({ start, end: start + 1, query: '' });
    requestAnimationFrame(() => {
      element?.focus();
      element?.setSelectionRange(start + 1, start + 1);
    });
  }

  // выбранная статья уходит из текста в плашки над полем
  function markArticle(event) {
    if (!mention) return;
    setText(text.slice(0, mention.start) + text.slice(mention.end));
    setMarked((current) => (current.some((item) => item.id === event.id) || current.length >= MAX_MARKED
      ? current : [...current, { id: event.id, title: event.title }]));
    setMention(null);
    field.current?.focus();
  }

  // articles – отмеченные статьи: по умолчанию плашки над полем, у подсказки – ее статья
  async function ask(question, articles = marked) {
    if (busy || !question.trim()) return;
    const chatId = active.id;
    const history = messages
      .filter((entry) => entry.status !== 'error')
      .map((entry) => ({ role: entry.role, content: entry.content }));
    // ответ дописывается в последнее сообщение того разговора, где задан вопрос
    const updateLast = (change) => updateChat(chatId, (current) => ({
      messages: current.messages.map((entry, index) => (
        index === current.messages.length - 1 ? { ...entry, ...change(entry) } : entry)),
    }));

    setBusyId(chatId);
    updateChat(chatId, (current) => ({
      updatedAt: Date.now(),
      messages: [
        ...current.messages,
        {
          role: 'user', content: question, time: currentTime(), articleTitle: articles.length ? null : article?.title,
          articles,
        },
        { role: 'assistant', content: '', sources: [], status: 'streaming', time: currentTime() },
      ],
    }));
    try {
      await streamChat({
        messages: [...history, { role: 'user', content: question }],
        articleId: active.articleId,
        // отмеченные статьи и статья разговора, без повторов
        articleIds: articles.length
          ? [...new Set([...(active.articleId ? [active.articleId] : []), ...articles.map((item) => item.id)])].slice(0, MAX_MARKED)
          : [],
        onStatus: (note) => updateLast(() => ({ note })),
        onTask: (taskText) => updateLast(() => ({ task: taskText })),
        onSources: (sources) => updateLast(() => ({ sources })),
        onText: (chunk) => updateLast((entry) => ({ content: entry.content + chunk })),
        onReset: () => updateLast(() => ({ content: '' })),
      });
      updateLast(() => ({ status: 'done' }));
    } catch (error) {
      updateLast(() => ({ status: 'error', content: error.message }));
    }
    setBusyId(null);
  }

  function submit(e) {
    e.preventDefault();
    const question = text.trim();
    // пока ассистент отвечает, поле не блокируется (иначе пропадает фокус), а набранный вопрос ждет
    if (!question || busy) return;
    setText('');
    setMention(null);
    ask(question);
    setMarked([]);
  }

  // Enter отправляет вопрос, Shift+Enter переносит строку, как в мессенджерах
  // в открытом списке статей стрелки выбирают, Enter отмечает статью, Escape закрывает список
  function onKeyDown(e) {
    if (mention && found.length) {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        const step = e.key === 'ArrowDown' ? 1 : -1;
        setFoundIndex((index) => (index + step + found.length) % found.length);
        return;
      }
      if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        markArticle(found[foundIndex]);
        return;
      }
    }
    if (mention && e.key === 'Escape') {
      setMention(null);
      return;
    }
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) submit(e);
  }

  function focusOn(id) {
    updateChat(active.id, () => ({ articleId: id }));
  }

  function openChat(id) {
    selectChat(id);
    setListOpen(false);
  }

  function newChat() {
    startChat();
    setListOpen(false);
  }

  if (user === null) {
    return (
      <>
        <div className="page-head">
          <div>
            <h1>ИИ-ассистент</h1>
            <p>Задайте вопрос по собранным статьям. Можно уточнять и расспрашивать о конкретной статье</p>
          </div>
        </div>
        <div className="card assistant-locked">
          <div className="icon-round"><Icon name="spark" /></div>
          <h2>Вопросы ИИ – после входа</h2>
          <p className="muted">Войдите в кабинет или зарегистрируйтесь, чтобы спрашивать ассистента о событиях и статьях.</p>
          <div className="form-actions">
            <Link className="btn btn-primary" to="/login" state={{ from: '/assistant' }}>Войти</Link>
            <Link className="btn" to="/register" state={{ from: '/assistant' }}>Зарегистрироваться</Link>
          </div>
        </div>
      </>
    );
  }

  return (
    <>
      <div className="page-head">
        <div>
          <h1>ИИ-ассистент</h1>
          <p>Задайте вопрос по собранным статьям. Можно уточнять и расспрашивать о конкретной статье</p>
          {/* строка о задаче есть сразу, пока задача грузится – пустая: иначе страница сдвигалась вниз */}
          {user && (
            <p className="small muted task-note">
              {task === null && '\u00a0'}
              {task && <>Учитываю вашу задачу: «{shorten(task)}». <Link to="/cabinet">Изменить</Link></>}
              {task === '' && <>Укажите текущую задачу в <Link to="/cabinet">кабинете</Link>: ассистент будет подбирать новости под нее.</>}
            </p>
          )}
        </div>
        <div className="page-head-side chats-open">
          <button className="btn" onClick={() => setListOpen(true)}>Разговоры ({chats.length})</button>
        </div>
      </div>

      <div className="assistant-layout">
        {/* на компьютере список стоит в боковом меню, здесь он только для телефона */}
        <aside className={listOpen ? 'chats open' : 'chats'} aria-label="Разговоры">
          <ChatList onSelect={openChat} onNew={newChat} onClose={() => setListOpen(false)} />
        </aside>

        <section className={messages.length ? 'assistant-main' : 'assistant-main empty'}>
          {messages.length === 0 && (
            <div className="assistant-hero">
              <div className="icon-round"><Icon name="spark" /></div>
              <h2>{active.articleId ? 'Что хотите узнать о статье?' : 'Что хотите узнать?'}</h2>
              <p className="muted">
                {active.articleId
                  ? 'Ассистент прочитал статью целиком. Выберите вопрос ниже или задайте свой.'
                  : 'Спросите о событиях, ценах, решениях властей или о конкретной статье: наберите «@», чтобы ее отметить.'}
              </p>
            </div>
          )}
          <div className="chat" aria-live="polite">
            {messages.map((entry, index) => (entry.role === 'user' ? (
              <div className="msg-line user" key={index}>
                <div className="msg">
                  {entry.articleTitle && <div className="msg-about">О статье «{entry.articleTitle}»</div>}
                  {entry.articles?.length > 0 && (
                    <div className="msg-about">
                      {entry.articles.length === 1 ? 'О статье ' : 'О статьях '}
                      {entry.articles.map((item, i) => (
                        <Fragment key={item.id}>{i > 0 && ', '}<Link to={`/event/${item.id}`}>«{item.title}»</Link></Fragment>
                      ))}
                    </div>
                  )}
                  {entry.content}
                  <span className="msg-time">{entry.time}</span>
                </div>
                <div className="avatar"><Icon name="user" /></div>
              </div>
            ) : (
              <div className="msg-line" key={index}>
                <div className="icon-round"><Icon name="spark" /></div>
                <div className="msg">
                  {entry.status === 'error' && <p>{entry.content}</p>}
                  {entry.status !== 'error' && !entry.content && (
                    <p className="muted">{entry.note || 'Ищу в статьях и пишу ответ...'}</p>
                  )}
                  {entry.status !== 'error' && entry.content && <Answer text={entry.content} sources={entry.sources} />}
                  {entry.status === 'done' && entry.task && (
                    <div className="small muted msg-task">Статьи подобраны по вашей задаче: «{shorten(entry.task)}»</div>
                  )}
                  {entry.status === 'done' && entry.sources.length > 0 && (
                    <div className="msg-sources">
                      <div className="msg-sources-title">Источники</div>
                      {entry.sources.map((source) => (source.url ? (
                        <div className="msg-source-row" key={source.n}>
                          <a href={source.url} target="_blank" rel="noopener noreferrer">[{source.n}] {source.title}</a>
                          <span className="small muted">
                            {' · из интернета: '}{source.source}
                            {source.trust && `, ${WEB_TRUST[source.trust]}`}
                            {source.date && `, ${formatDate(new Date(source.date))}`}
                          </span>
                        </div>
                      ) : (
                        <div className="msg-source-row" key={source.n}>
                          <Link to={`/event/${source.id}`}>[{source.n}] {source.title}</Link>
                          <span className="small muted"> · {source.source}, {formatDate(new Date(source.date))}</span>
                          {source.id !== active.articleId && (
                            <button className="link-btn small" onClick={() => focusOn(source.id)} disabled={busy}>
                              Спросить об этой статье
                            </button>
                          )}
                        </div>
                      )))}
                    </div>
                  )}
                </div>
              </div>
            )))}
            <div ref={bottom} />
          </div>

          {/* плашка статьи появляется сразу, заголовок – когда загрузится: поле под ней не сдвигается */}
          {active.articleId && (
            <div className="chat-focus">
              <Icon name="doc" />
              <span>
                {article ? `Вопросы о статье «${article.title}»` : articleReady ? 'Вопросы о статье' : 'Вопросы о статье: загружаем заголовок...'}
              </span>
              <button className="icon-btn" aria-label="Спрашивать по всем статьям" title="Спрашивать по всем статьям"
                      onClick={() => updateChat(active.id, () => ({ articleId: null }))}>
                <Icon name="close" />
              </button>
            </div>
          )}

          {marked.length > 0 && (
            <div className="tags marked-articles">
              <span className="small muted">Статьи в вопросе:</span>
              {marked.map((item) => (
                <button type="button" className="chip" key={item.id} aria-label={`Убрать статью: ${item.title}`}
                        onClick={() => setMarked((current) => current.filter((other) => other.id !== item.id))}>
                  <span className="chip-text">{item.title}</span> <Icon name="close" />
                </button>
              ))}
            </div>
          )}

          <form className="ask-form" onSubmit={submit} ref={form}>
            {mention && (
              <div className={mentionPlace.below ? 'mention-list below' : 'mention-list'} style={{ maxHeight: mentionPlace.height }}
                   role="listbox" aria-label="Отметить статью">
                <div className="small muted mention-head">
                  {mention.query ? `Статьи со словами «${mention.query}»` : 'Свежие статьи: наберите слова после «@»'}
                </div>
                {found.length === 0 && <div className="small muted mention-empty">Ничего не найдено.</div>}
                {found.map((event, index) => (
                  <button type="button" role="option" aria-selected={index === foundIndex} key={event.id}
                          className={index === foundIndex ? 'mention-item active' : 'mention-item'}
                          onMouseDown={(e) => { e.preventDefault(); markArticle(event); }}
                          onMouseEnter={() => setFoundIndex(index)}>
                    <span>{event.title}</span>
                    <span className="small muted">{event.source}, {event.shortDate}</span>
                  </button>
                ))}
              </div>
            )}
            <button type="button" className="icon-btn attach-btn" aria-label="Отметить статью в вопросе"
                    title="Отметить статью в вопросе (или наберите @)" disabled={marked.length >= MAX_MARKED}
                    onClick={openMention}>
              @
            </button>
            <textarea
              ref={field}
              rows={1}
              aria-label="Ваш вопрос"
              aria-expanded={Boolean(mention)}
              placeholder={busy ? 'Ассистент отвечает...' : article ? 'Спросите об этой статье...' : 'Напишите ваш вопрос, @ – отметить статью...'}
              autoComplete="off"
              value={text}
              onChange={onTextChange}
              onKeyDown={onKeyDown}
              onBlur={() => setMention(null)}
            />
            <button className="send-btn" aria-label="Отправить вопрос" title="Отправить вопрос" disabled={busy}>
              <Icon name="send" />
            </button>
          </form>
          {messages.length === 0 && shownSuggestions === null && (
            <div className="suggest-cards" aria-hidden="true">
              {Array.from({ length: SUGGESTIONS }, (_, index) => (
                <div className="suggest-card skeleton" key={index}>
                  <span className="skeleton-line" />
                  <span className="skeleton-line short" />
                </div>
              ))}
            </div>
          )}
          {messages.length === 0 && shownSuggestions?.length > 0 && (
            <div className="suggest-cards" aria-label="Что можно спросить">
              {shownSuggestions.map((item) => (
                <button type="button" className="suggest-card" key={item.key} disabled={busy}
                        onClick={() => ask(item.text, item.articles || [])}>
                  <Icon name={item.icon} />
                  <span>
                    <span className="suggest-text">{item.text}</span>
                    <span className="small muted">{item.hint}</span>
                  </span>
                </button>
              ))}
            </div>
          )}

          <p className="small muted chat-note">
            Ассистент отвечает по собранным статьям, а если в них нет ответа, ищет в интернете или отвечает
            по общим знаниям и говорит об этом. Ссылки в ответе ведут на статьи и найденные страницы. Проверяйте первоисточник перед тем, как использовать ответ в работе.
          </p>
        </section>
      </div>
    </>
  );
}

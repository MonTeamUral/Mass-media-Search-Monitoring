import { Fragment, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useApp } from '../AppContext.jsx';
import { api } from '../api/client.js';
import { streamChat } from '../api/chat.js';
import { formatDate, formatTime } from '../live.jsx';
import { groupChats } from '../chatHistory.js';
import Icon from '../components/Icon.jsx';

// ТЕСТОВАЯ ВЕРСИЯ: настоящий разговор. Ассистент находит статьи по смыслу и отвечает по ним, а если
// в статьях нет ответа, ищет в интернете; про одну статью можно расспросить отдельно, тогда модель видит её целиком.
// Разговоров может быть много, как вкладок в ChatGPT: к любому можно вернуться.
const QUESTIONS = [
  'Что меняется для пенсионеров?',
  'Почему дорожают продукты?',
  'Какие проблемы у аграриев?',
];

const currentTime = () => formatTime(new Date());

// надежность страницы из интернета (backend/app/web_search.py)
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

// Список разговоров слева, как в ChatGPT: можно вернуться к любому и продолжить его
function ChatList({ chats, activeId, busyId, onSelect, onNew, onDelete, onClose }) {
  const [confirming, setConfirming] = useState(null);
  return (
    <>
      <div className="chats-head">
        <button className="btn btn-primary chats-new" onClick={onNew}>
          <Icon name="assistant" /> Новый разговор
        </button>
        <button className="icon-btn chats-close" aria-label="Закрыть список разговоров" onClick={onClose}>
          <Icon name="close" />
        </button>
      </div>
      <div className="chats-body">
        {chats.length === 0 && <p className="small muted chats-empty">Здесь появятся ваши разговоры с ассистентом.</p>}
        {groupChats(chats).map((group) => (
          <div key={group.title}>
            <div className="chats-group">{group.title}</div>
            {group.chats.map((item) => (
              <div className={item.id === activeId ? 'chats-item active' : 'chats-item'} key={item.id}>
                {confirming === item.id ? (
                  <div className="chats-confirm">
                    <span>Удалить разговор?</span>
                    <button className="link-btn" onClick={() => { onDelete(item.id); setConfirming(null); }}>Удалить</button>
                    <button className="link-btn" onClick={() => setConfirming(null)}>Отмена</button>
                  </div>
                ) : (
                  <>
                    <button className="chats-title" onClick={() => onSelect(item.id)} title={item.title}>
                      {item.title}
                      {item.id === busyId && <span className="small muted"> · отвечает...</span>}
                    </button>
                    <button className="icon-btn chats-delete" aria-label={`Удалить разговор «${item.title}»`}
                            title="Удалить разговор" onClick={() => setConfirming(item.id)} disabled={item.id === busyId}>
                      <Icon name="close" />
                    </button>
                  </>
                )}
              </div>
            ))}
          </div>
        ))}
      </div>
    </>
  );
}

export default function Assistant() {
  const { chat } = useApp();
  const { active, chats, selectChat, startChat, updateChat, deleteChat } = chat;
  const [params, setParams] = useSearchParams();
  const [article, setArticle] = useState(null);
  const [text, setText] = useState('');
  // в каком разговоре ассистент сейчас печатает ответ
  const [busyId, setBusyId] = useState(null);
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

  // о какой статье разговор: заголовок для плашки над полем ввода
  useEffect(() => {
    if (!active.articleId) { setArticle(null); return; }
    api(`/news/${active.articleId}`).then(setArticle).catch(() => setArticle(null));
  }, [active.articleId]);

  useEffect(() => { bottom.current?.scrollIntoView({ block: 'end' }); }, [messages, active.id]);

  // поле растет вместе с текстом; выше max-height из styles.css появляется прокрутка
  useLayoutEffect(() => {
    const element = field.current;
    if (!element) return;
    element.style.height = 'auto';
    element.style.height = `${element.scrollHeight}px`;
  }, [text]);

  async function ask(question) {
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
        { role: 'user', content: question, time: currentTime(), articleTitle: article?.title },
        { role: 'assistant', content: '', sources: [], status: 'streaming', time: currentTime() },
      ],
    }));
    try {
      await streamChat({
        messages: [...history, { role: 'user', content: question }],
        articleId: active.articleId,
        onStatus: (note) => updateLast(() => ({ note })),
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
    ask(question);
  }

  // Enter отправляет вопрос, Shift+Enter переносит строку, как в мессенджерах
  function onKeyDown(e) {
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

  return (
    <>
      <div className="page-head">
        <div>
          <div className="title-row">
            <h1>ИИ-ассистент</h1>
            <span className="badge beta">beta</span>
          </div>
          <p>Задайте вопрос по собранным статьям. Можно уточнять и расспрашивать о конкретной статье</p>
        </div>
        <div className="page-head-side chats-open">
          <button className="btn" onClick={() => setListOpen(true)}>Разговоры ({chats.length})</button>
        </div>
      </div>

      <div className="assistant-layout">
        <aside className={listOpen ? 'chats open' : 'chats'} aria-label="Разговоры">
          <ChatList
            chats={chats}
            activeId={active.id}
            busyId={busyId}
            onSelect={openChat}
            onNew={newChat}
            onDelete={deleteChat}
            onClose={() => setListOpen(false)}
          />
        </aside>

        <section className="assistant-main">
          <div className="chat" aria-live="polite">
            {messages.map((entry, index) => (entry.role === 'user' ? (
              <div className="msg-line user" key={index}>
                <div className="msg">
                  {entry.articleTitle && <div className="msg-about">О статье «{entry.articleTitle}»</div>}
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

          {messages.length === 0 && (
            <>
              <div className="suggest-title">Можно спросить:</div>
              <div className="suggest">
                {QUESTIONS.map((question) => (
                  <button className="chip" onClick={() => ask(question)} key={question} disabled={busy}>{question}</button>
                ))}
              </div>
            </>
          )}

          {article && (
            <div className="chat-focus">
              <Icon name="doc" />
              <span>Вопросы о статье «{article.title}»</span>
              <button className="icon-btn" aria-label="Спрашивать по всем статьям" title="Спрашивать по всем статьям"
                      onClick={() => updateChat(active.id, () => ({ articleId: null }))}>
                <Icon name="close" />
              </button>
            </div>
          )}

          <form className="ask-form" onSubmit={submit}>
            <textarea
              ref={field}
              rows={1}
              aria-label="Ваш вопрос"
              placeholder={busy ? 'Ассистент отвечает...' : article ? 'Спросите об этой статье...' : 'Напишите ваш вопрос...'}
              autoComplete="off"
              value={text}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={onKeyDown}
            />
            <button className="send-btn" aria-label="Отправить вопрос" title="Отправить вопрос" disabled={busy}>
              <Icon name="send" />
            </button>
          </form>
          <p className="small muted chat-note">
            Ассистент отвечает по собранным статьям, а если в них нет ответа, ищет в интернете. Ссылки в ответе ведут
            на статьи и найденные страницы. Проверяйте первоисточник перед тем, как использовать ответ в работе.
          </p>
        </section>
      </div>
    </>
  );
}

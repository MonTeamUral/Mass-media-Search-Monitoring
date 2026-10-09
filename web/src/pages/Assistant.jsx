import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useApp } from '../AppContext.jsx';
import { EVENTS, QUESTIONS } from '../data.js';
import Icon from '../components/Icon.jsx';

const sourceOf = (id) => EVENTS.find((event) => event.id === id).source;

function Answer({ answer }) {
  if (!answer) {
    return (
      <p>
        В макете ассистент отвечает только на вопросы из подсказок. В рабочей версии ответ будет
        составлен по всем собранным сообщениям.
      </p>
    );
  }
  return (
    <>
      <p>{answer.intro}</p>
      <ol>
        {answer.points.map((point) => (
          <li key={point.title}>
            <strong>{point.title}</strong>: {point.text}{' '}
            <Link className="msg-source" to={`/event/${point.event}`}>Источник: {sourceOf(point.event)}</Link>
          </li>
        ))}
      </ol>
      <Link className="msg-more" to="/events">
        Показать связанные события ({answer.related}) <Icon name="chevronRight" />
      </Link>
    </>
  );
}

function currentTime() {
  return new Date().toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' });
}

export default function Assistant() {
  const { chatLog, setChatLog } = useApp();
  const [text, setText] = useState('');

  function ask(question) {
    const answer = QUESTIONS.find((item) => item.q.toLowerCase() === question.toLowerCase()) || null;
    setChatLog((log) => [...log, { question, answer, time: currentTime() }]);
  }

  function submit(e) {
    e.preventDefault();
    const question = text.trim();
    if (!question) return;
    setText('');
    ask(question);
  }

  return (
    <>
      <div className="page-head">
        <div>
          <div className="title-row">
            <h1>ИИ-ассистент</h1>
            <span className="badge beta">beta</span>
          </div>
          <p>Задайте вопрос или попросите сделать сводку по интересующей теме</p>
        </div>
      </div>

      <div className="chat" aria-live="polite">
        {chatLog.map((entry, index) => (
          // записи только добавляются, поэтому порядковый номер подходит как ключ
          <div className="chat" key={index}>
            <div className="msg-line user">
              <div className="msg">
                {entry.question}
                <span className="msg-time">{entry.time}</span>
              </div>
              <div className="avatar"><Icon name="user" /></div>
            </div>
            <div className="msg-line">
              <div className="icon-round"><Icon name="spark" /></div>
              <div className="msg"><Answer answer={entry.answer} /></div>
            </div>
          </div>
        ))}
      </div>

      <div className="suggest-title">Можно спросить:</div>
      <div className="suggest">
        {QUESTIONS.map((item) => (
          <button className="chip" onClick={() => ask(item.q)} key={item.q}>{item.q}</button>
        ))}
      </div>

      <form className="ask-form" onSubmit={submit}>
        <input
          type="text"
          aria-label="Ваш вопрос"
          placeholder="Напишите ваш вопрос..."
          autoComplete="off"
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <button className="send-btn" aria-label="Отправить вопрос" title="Отправить вопрос">
          <Icon name="send" />
        </button>
      </form>
      <p className="small muted chat-note">
        Ассистент отвечает только по собранным сообщениям и к каждому выводу даёт ссылку на источник.
        Проверяйте первоисточник перед тем, как использовать ответ в работе.
      </p>
    </>
  );
}

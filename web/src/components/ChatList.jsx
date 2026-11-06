import { useState } from 'react';
import { useApp } from '../AppContext.jsx';
import { groupChats } from '../chatHistory.js';
import Icon from './Icon.jsx';

// ищем и по названию разговора, и по тексту вопросов и ответов
function matches(chat, query) {
  if (!query) return true;
  return chat.title.toLowerCase().includes(query)
    || chat.messages.some((entry) => entry.content.toLowerCase().includes(query));
}

// Список разговоров, как в ChatGPT: кнопка «Новый разговор» и поиск закреплены сверху, список прокручивается.
// На компьютере стоит в боковом меню, на телефоне открывается поверх страницы (onClose).
export default function ChatList({ onSelect, onNew, onClose }) {
  const { chat } = useApp();
  const { chats, active, busyId, deleteChat } = chat;
  const [confirming, setConfirming] = useState(null);
  const [query, setQuery] = useState('');
  const found = chats.filter((item) => matches(item, query.trim().toLowerCase()));

  return (
    <>
      <div className="chats-head">
        <button className="btn btn-primary chats-new" onClick={onNew}>
          <Icon name="assistant" /> Новый разговор
        </button>
        {onClose && (
          <button className="icon-btn chats-close" aria-label="Закрыть список разговоров" onClick={onClose}>
            <Icon name="close" />
          </button>
        )}
      </div>
      {chats.length > 0 && (
        <div className="search chats-search">
          <Icon name="search" />
          <input type="search" placeholder="Поиск по разговорам" aria-label="Поиск по разговорам"
                 value={query} onChange={(e) => setQuery(e.target.value)} />
        </div>
      )}
      <div className="chats-body">
        {chats.length === 0 && <p className="small muted chats-empty">Здесь появятся ваши разговоры с ассистентом.</p>}
        {chats.length > 0 && found.length === 0 && <p className="small muted chats-empty">Ничего не найдено.</p>}
        {groupChats(found).map((group) => (
          <div key={group.title}>
            <div className="chats-group">{group.title}</div>
            {group.chats.map((item) => (
              <div className={item.id === active.id ? 'chats-item active' : 'chats-item'} key={item.id}>
                {confirming === item.id ? (
                  <div className="chats-confirm">
                    <span>Удалить разговор?</span>
                    <button className="link-btn" onClick={() => { deleteChat(item.id); setConfirming(null); }}>Удалить</button>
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

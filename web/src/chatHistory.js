// Разговоры с ассистентом в браузере (localStorage), как вкладки в ChatGPT.
// Чтобы они были на всех устройствах, их нужно хранить на сервере, привязанными к аккаунту.
import { useCallback, useEffect, useMemo, useState } from 'react';

const KEY = 'msmm.chats';
// так называлась история единственного разговора в прошлой версии: переносим её в список
const OLD_KEY = 'msmm.chat';
const MAX_CHATS = 50;
// сколько последних сообщений хранить в разговоре: старые всё равно не попадают в контекст модели
const MAX_MESSAGES = 60;
const TITLE_LENGTH = 60;

const newId = () => `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
const emptyChat = (articleId = null) => ({ id: newId(), title: '', articleId, messages: [], updatedAt: Date.now() });

// если страницу закрыли, пока ассистент печатал, ответ так и останется недописанным
const interrupted = (entry) => (entry.status === 'streaming'
  ? { ...entry, status: 'error', content: 'Ответ прервался: страницу перезагрузили. Задайте вопрос ещё раз.' }
  : entry);

function load() {
  try {
    const saved = JSON.parse(localStorage.getItem(KEY) || 'null');
    if (Array.isArray(saved)) return saved.map((chat) => ({ ...chat, messages: chat.messages.map(interrupted) }));
    const old = JSON.parse(localStorage.getItem(OLD_KEY) || '[]');
    if (Array.isArray(old) && old.length) {
      localStorage.removeItem(OLD_KEY);
      return [{ ...emptyChat(), title: titleFrom(old), messages: old.map(interrupted) }];
    }
  } catch {
    // повреждённые данные: начинаем с чистого листа
  }
  return [];
}

function save(chats) {
  try {
    const kept = chats
      .filter((chat) => chat.messages.length)
      .sort((a, b) => b.updatedAt - a.updatedAt)
      .slice(0, MAX_CHATS)
      .map((chat) => ({ ...chat, messages: chat.messages.slice(-MAX_MESSAGES) }));
    localStorage.setItem(KEY, JSON.stringify(kept));
  } catch {
    // приватный режим или нет места: разговоры проживут до перезагрузки
  }
}

function titleFrom(messages) {
  const first = messages.find((entry) => entry.role === 'user')?.content.trim() || 'Новый разговор';
  return first.length > TITLE_LENGTH ? `${first.slice(0, TITLE_LENGTH).trimEnd()}...` : first;
}

// «Сегодня», «Вчера», «Последние 7 дней», «Ранее», как в списке разговоров ChatGPT
export function groupChats(chats) {
  const startOfToday = new Date().setHours(0, 0, 0, 0);
  const day = 24 * 60 * 60 * 1000;
  const groups = [
    { title: 'Сегодня', from: startOfToday },
    { title: 'Вчера', from: startOfToday - day },
    { title: 'Последние 7 дней', from: startOfToday - 7 * day },
    { title: 'Ранее', from: -Infinity },
  ].map((group) => ({ ...group, chats: [] }));
  for (const chat of [...chats].sort((a, b) => b.updatedAt - a.updatedAt)) {
    groups.find((group) => chat.updatedAt >= group.from).chats.push(chat);
  }
  return groups.filter((group) => group.chats.length);
}

export function useChats() {
  const [chats, setChats] = useState(() => {
    const saved = load();
    return saved.length ? saved : [emptyChat()];
  });
  const [activeId, setActiveId] = useState(() => [...chats].sort((a, b) => b.updatedAt - a.updatedAt)[0].id);
  // в каком разговоре ассистент сейчас печатает ответ: видно и на странице, и в списке в боковом меню
  const [busyId, setBusyId] = useState(null);

  useEffect(() => save(chats), [chats]);

  const active = chats.find((chat) => chat.id === activeId) ?? chats[0];

  // изменения адресуются конкретному разговору: ответ дописывается туда, где задан вопрос,
  // даже если пользователь уже переключился на другой разговор
  const updateChat = useCallback((id, change) => {
    setChats((current) => current.map((chat) => {
      if (chat.id !== id) return chat;
      const next = { ...chat, ...change(chat) };
      return { ...next, title: next.title || titleFrom(next.messages) };
    }));
  }, []);

  const startChat = useCallback((articleId = null) => {
    // пустой разговор не плодим: если текущий ещё пустой, используем его
    const blank = chats.find((chat) => chat.id === activeId && !chat.messages.length);
    if (blank) {
      updateChat(blank.id, () => ({ articleId, updatedAt: Date.now() }));
      return blank.id;
    }
    const chat = emptyChat(articleId);
    setChats((current) => [chat, ...current]);
    setActiveId(chat.id);
    return chat.id;
  }, [chats, activeId, updateChat]);

  const deleteChat = useCallback((id) => {
    setChats((current) => {
      const rest = current.filter((chat) => chat.id !== id);
      const next = rest.length ? rest : [emptyChat()];
      if (id === activeId) setActiveId([...next].sort((a, b) => b.updatedAt - a.updatedAt)[0].id);
      return next;
    });
  }, [activeId]);

  return useMemo(() => ({
    chats: chats.filter((chat) => chat.messages.length),
    active,
    busyId,
    setBusyId,
    selectChat: setActiveId,
    startChat,
    updateChat,
    deleteChat,
  }), [chats, active, busyId, startChat, updateChat, deleteChat]);
}

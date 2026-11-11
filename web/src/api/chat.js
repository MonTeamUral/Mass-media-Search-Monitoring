// Разговор с ассистентом. Ответ приходит потоком событий (text/event-stream),
// поэтому здесь не api() из client.js, а чтение ответа по кускам.

import { tokenStore } from './client.js';
import { clientHeaders } from './track.js';

export async function streamChat({ messages, articleId, articleIds = [], onStatus, onTask, onSources, onText, onReset }) {
  // вопросы ИИ – только после входа: модель дорогая, а кабинет может быть открыт в интернет
  const token = tokenStore.get();
  const response = await fetch('/api/assistant/chat', {
    method: 'POST',
    headers: {
      ...clientHeaders(),
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    // article_ids – статьи, отмеченные в вопросе через «@»: если они есть, модель отвечает по ним
    body: JSON.stringify({ messages, article_id: articleId ?? null, article_ids: articleIds }),
  });

  if (!response.ok) {
    const data = await response.json().catch(() => null);
    if (response.status === 401) throw new Error('Войдите в кабинет, чтобы задавать вопросы ИИ.');
    throw new Error(data?.error?.message ?? 'Ассистент не ответил. Попробуйте ещё раз.');
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  // события разделены пустой строкой: «event: имя» и «data: json»
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let end;
    while ((end = buffer.indexOf('\n\n')) !== -1) {
      const block = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      const name = block.match(/^event: (.*)$/m)?.[1];
      const data = JSON.parse(block.match(/^data: (.*)$/m)?.[1] ?? '{}');
      // пока ассистент ищет в интернете: «Ищу в интернете: ...»
      if (name === 'status') onStatus(data.text);
      // статьи подобраны по текущей задаче пользователя из кабинета
      else if (name === 'task') onTask?.(data.text);
      else if (name === 'sources') onSources(data);
      else if (name === 'delta') onText(data.text);
      // модель сбилась на другой язык: начатый ответ стирается, следом придёт новый
      else if (name === 'reset') onReset();
      else if (name === 'error') throw new Error(data.message);
    }
  }
}

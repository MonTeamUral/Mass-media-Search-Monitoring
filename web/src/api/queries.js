// Поисковые запросы жителей (#33): настроения по сферам жизни, списки запросов, решения и слова-фильтры.
// Контракт: contracts/openapi.yaml, тег queries
import { api } from './client.js';
import { isoDate } from '../live.jsx';

function query({ region, from, to, ...rest }) {
  const params = new URLSearchParams();
  if (region) params.set('region', region);
  if (from) params.set('date_from', isoDate(from));
  if (to) params.set('date_to', isoDate(to));
  Object.entries(rest).forEach(([key, value]) => value !== undefined && value !== null && params.set(key, String(value)));
  return params.toString();
}

export const fetchMoods = (filter) => api(`/queries/moods?${query(filter)}`);
// view: mood – настроения, hidden – скрытые; sphere: id сферы, 0 – без сферы
export const fetchQueries = (filter) => api(`/queries?${query(filter)}`);
export const fetchQuery = (id, region) => api(`/queries/${id}?${query({ region })}`);
// decision: show, hide или null – вернуть решение модели
export const decideQuery = (id, decision) => api(`/queries/${id}/decision`, { method: 'PUT', body: { decision } });
export const fetchStoplist = () => api('/queries/stoplist');
export const addStopPhrase = (phrase) => api('/queries/stoplist', { method: 'POST', body: { phrase } });
export const deleteStopPhrase = (id) => api(`/queries/stoplist/${id}`, { method: 'DELETE' });

// «≈ 1 200 поисков»
export function searches(count) {
  const n = Math.abs(count) % 100;
  const last = n % 10;
  const word = n > 10 && n < 20 ? 'поисков' : last === 1 ? 'поиск' : last >= 2 && last <= 4 ? 'поиска' : 'поисков';
  return `≈ ${count.toLocaleString('ru-RU')} ${word}`;
}

export function queriesWord(count) {
  const n = Math.abs(count) % 100;
  const last = n % 10;
  if (n > 10 && n < 20) return 'запросов';
  if (last === 1) return 'запрос';
  return last >= 2 && last <= 4 ? 'запроса' : 'запросов';
}

// тревожность запроса: 0 – спокойно, 1 – беспокойство, 2 – сильная тревога
export const CONCERN = {
  1: { label: 'беспокойство', tone: 'orange' },
  2: { label: 'сильная тревога', tone: 'red' },
};

// почему запрос не считается настроением жителей
export function hiddenReason(item) {
  switch (item.hidden_reason) {
    case 'decision': return 'скрыт вручную';
    case 'stoplist': return `есть слово-фильтр «${item.stop_phrase}»`;
    case 'pending': return 'ИИ еще не разобрал запрос';
    case 'event': return 'интерес к событию, а не забота жителей';
    case 'entertainment': return 'развлечения, спорт, знаменитости';
    case 'navigation': return 'переход на сайт';
    default: return 'не о заботах жителей';
  }
}

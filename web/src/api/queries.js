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

// «1 тема», «3 темы», «13 тем»: так в кабинете называются запросы жителей, слово «запрос» госслужащему ничего не говорит
export function topicsWord(count) {
  const n = Math.abs(count) % 100;
  const last = n % 10;
  if (n > 10 && n < 20) return 'тем';
  if (last === 1) return 'тема';
  return last >= 2 && last <= 4 ? 'темы' : 'тем';
}

// Что ищут – словами ИИ (summary), а не сам запрос: «танкер» без пояснения непонятен. Без разбора – запрос в кавычках
export const queryTitle = (item) => item.summary || `«${item.text}»`;

// Коротко о заботах жителей по данным /api/queries/moods: сколько тем, о чем чаще всего, сколько тревожных.
// period – «За неделю», «Сегодня»; сферы перечисляются после двоеточия, чтобы не склонять их названия
export function moodSummary(data, period) {
  const total = data?.total;
  if (!total?.queries) return '';
  const top = data.spheres
    .filter((sphere) => sphere.id !== null && sphere.queries > 0)
    .sort((a, b) => b.traffic - a.traffic)
    .slice(0, 2)
    .map((sphere) => sphere.name.charAt(0).toLowerCase() + sphere.name.slice(1));
  const worried = data.spheres.reduce((sum, sphere) => sum + sphere.worried, 0);
  const parts = [`${period} – ${total.queries} ${topicsWord(total.queries)} о повседневных заботах, ${searches(total.traffic)}.`];
  if (top.length) parts.push(`Чаще всего ищут: ${top.join(', ')}.`);
  if (worried) parts.push(`Из них тревожных: ${worried}.`);
  return parts.join(' ');
}

import { useCallback, useState } from 'react';

// Состояние страниц, которое переживает уход со страницы: выбранный период, вкладка, загруженный список.
// Открыл статью из ленты, нажал «Назад» – лента та же, с тем же отбором и на том же месте, а не заново с начала.
// Хранится в памяти вкладки браузера: после перезагрузки страница открывается как обычно.
const memory = new Map();

export function useRemembered(key, initial) {
  const [value, setValue] = useState(() => (memory.has(key) ? memory.get(key) : initial));
  const set = useCallback((next) => {
    setValue((current) => {
      const value = typeof next === 'function' ? next(current) : next;
      memory.set(key, value);
      return value;
    });
  }, [key]);
  return [value, set];
}

// Последние загруженные данные страницы по ключу отбора: при возврате показываются сразу, пока грузятся свежие.
// Хранится немного ключей: старые вытесняются
const CACHE_SIZE = 12;
const cache = new Map();

export function cached(key) {
  return cache.get(key);
}

export function keep(key, value) {
  cache.delete(key);
  cache.set(key, value);
  while (cache.size > CACHE_SIZE) cache.delete(cache.keys().next().value);
}

// Положение прокрутки каждой открытой страницы (по ключу записи в истории браузера)
const positions = new Map();

export const savePosition = (key, y) => positions.set(key, y);
export const savedPosition = (key) => positions.get(key);

// Вернуть прокрутку: данные страницы догружаются, поэтому пробуем, пока страница не станет достаточно длинной.
// Возвращает отмену – если человек ушел раньше
const RESTORE_TRIES = 40;
const RESTORE_STEP_MS = 100;

export function restoreScroll(y) {
  let tries = 0;
  let timer = null;
  // человек сам начал листать – больше не двигаем страницу
  const stop = () => {
    clearTimeout(timer);
    ['wheel', 'touchstart', 'keydown'].forEach((name) => window.removeEventListener(name, stop));
  };
  const step = () => {
    const max = document.documentElement.scrollHeight - window.innerHeight;
    window.scrollTo(0, Math.min(y, Math.max(0, max)));
    tries += 1;
    if (max >= y || tries >= RESTORE_TRIES) { stop(); return; }
    timer = setTimeout(step, RESTORE_STEP_MS);
  };
  ['wheel', 'touchstart', 'keydown'].forEach((name) => window.addEventListener(name, stop, { passive: true }));
  step();
  return stop;
}

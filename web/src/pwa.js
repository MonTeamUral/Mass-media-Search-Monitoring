import { useSyncExternalStore } from 'react';

// Браузер присылает событие beforeinstallprompt один раз и рано,
// поэтому ловим его при загрузке модуля, а не в компоненте.
let installEvent = null;
const listeners = new Set();
const emit = () => listeners.forEach((listener) => listener());

window.addEventListener('beforeinstallprompt', (event) => {
  event.preventDefault();
  installEvent = event;
  emit();
});
window.addEventListener('appinstalled', () => {
  installEvent = null;
  emit();
});

function subscribeInstall(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

// Возвращает функцию установки приложения или null, если установка сейчас недоступна
export function useInstall() {
  const event = useSyncExternalStore(subscribeInstall, () => installEvent);
  if (!event) return null;
  return async () => {
    event.prompt();
    await event.userChoice;
    installEvent = null;
    emit();
  };
}

function subscribeOnline(listener) {
  window.addEventListener('online', listener);
  window.addEventListener('offline', listener);
  return () => {
    window.removeEventListener('online', listener);
    window.removeEventListener('offline', listener);
  };
}

export function useOnline() {
  return useSyncExternalStore(subscribeOnline, () => navigator.onLine);
}

// Приложение открыто как установленное, а не во вкладке браузера
export const isStandalone = () =>
  window.matchMedia('(display-mode: standalone)').matches || window.navigator.standalone === true;

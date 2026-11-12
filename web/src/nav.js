// Разделы приложения. На компьютере показываются в боковом меню, на телефоне в нижнем.
// short: короткая подпись для нижнего меню; mobile: false – не в нижнем меню телефона (туда влезает шесть
// разделов; источники открываются с плитки «Источники» на главной).
export const NAV = [
  { to: '/', icon: 'home', label: 'Главная' },
  { to: '/events', icon: 'events', label: 'События' },
  { to: '/map', icon: 'map', label: 'Карта' },
  { to: '/queries', icon: 'search', label: 'Запросы жителей', short: 'Запросы' },
  { to: '/sources', icon: 'sources', label: 'Источники', mobile: false },
  { to: '/assistant', icon: 'assistant', label: 'ИИ-ассистент', short: 'Ассистент' },
  { to: '/cabinet', icon: 'user', label: 'Кабинет' },
];

// Страницы, которые в меню относятся к разделу «Кабинет»: сам кабинет, подключение ассистента, вход
export const inCabinet = (pathname) =>
  pathname.startsWith('/cabinet') || pathname === '/login' || pathname === '/register';

// Раздел только для администраторов (ADMIN_EMAILS): в боковом меню, на телефоне – ссылка из кабинета
export const ADMIN_NAV = { to: '/admin', icon: 'trend', label: 'Аналитика' };

export const LAST_UPDATE = '10:42 26.09.2026';

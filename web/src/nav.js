// Разделы приложения. На компьютере показываются в боковом меню, на телефоне в нижнем.
// short: короткая подпись для нижнего меню.
export const NAV = [
  { to: '/', icon: 'home', label: 'Главная' },
  { to: '/events', icon: 'events', label: 'События' },
  { to: '/queries', icon: 'search', label: 'Запросы жителей', short: 'Запросы' },
  { to: '/sources', icon: 'sources', label: 'Источники' },
  { to: '/assistant', icon: 'assistant', label: 'ИИ-ассистент', short: 'Ассистент' },
  { to: '/cabinet', icon: 'user', label: 'Кабинет' },
];

// Страницы, которые в меню относятся к разделу «Кабинет»: сам кабинет, подключение ассистента, вход
export const inCabinet = (pathname) =>
  pathname.startsWith('/cabinet') || pathname === '/login' || pathname === '/register';

export const LAST_UPDATE = '10:42 26.09.2026';

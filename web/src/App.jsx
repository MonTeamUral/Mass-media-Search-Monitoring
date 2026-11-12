import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Route, Routes, useLocation, useNavigationType } from 'react-router-dom';
import { AppContext } from './AppContext.jsx';
import { useChats } from './chatHistory.js';
import Sidebar from './components/Sidebar.jsx';
import { BottomNav, MobileHeader } from './components/MobileNav.jsx';
import { useOnline } from './pwa.js';
import Home from './pages/Home.jsx';
import Events from './pages/Events.jsx';
import EventDetail from './pages/EventDetail.jsx';
import Sources from './pages/Sources.jsx';
import MapPage from './pages/MapPage.jsx';
import Queries from './pages/Queries.jsx';
import Assistant from './pages/Assistant.jsx';
import Login from './pages/Login.jsx';
import Cabinet from './pages/Cabinet.jsx';
import Connect from './pages/Connect.jsx';
import Admin from './pages/Admin.jsx';
import { RequireAuth } from './auth.jsx';
import { pageName, track } from './api/track.js';
import { restoreScroll, savePosition, savedPosition } from './remember.js';

const NOTICE_TIME = 5000;

export default function App() {
  const [notice, setNotice] = useState('');
  // список разговоров с ассистентом, сохраняется в браузере
  const chat = useChats();
  const timer = useRef();
  const location = useLocation();
  const { pathname } = location;
  const navigationType = useNavigationType();
  // какая страница сейчас показана: на нее не ведут ни смена отбора в адресе, ни «Назад» внутри страницы
  const shownPath = useRef(null);
  const online = useOnline();

  const notify = useCallback((text) => {
    setNotice(text);
    window.scrollTo(0, 0);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setNotice(''), NOTICE_TIME);
  }, []);

  // Прокрутка запоминается для каждой записи истории браузера. «Назад» и «Вперед» возвращают на то же место
  // (страница догружает данные, поэтому restoreScroll ждет, пока она станет достаточно длинной), а новая
  // страница открывается сверху. Смена отбора в адресе (replace) прокрутку не трогает
  useEffect(() => {
    if ('scrollRestoration' in window.history) window.history.scrollRestoration = 'manual';
  }, []);

  useEffect(() => {
    const { key } = location;
    if (navigationType === 'REPLACE') savePosition(key, window.scrollY);
    const save = () => savePosition(key, window.scrollY);
    window.addEventListener('scroll', save, { passive: true });
    return () => window.removeEventListener('scroll', save);
  }, [location.key]);

  useEffect(() => {
    const pageChanged = shownPath.current !== pathname;
    shownPath.current = pathname;
    if (pageChanged) {
      setNotice('');
      // журнал действий: открытая страница
      track('page', pageName(pathname));
    }
    if (navigationType === 'POP') return restoreScroll(savedPosition(location.key) ?? 0);
    if (pageChanged) window.scrollTo(0, 0);
    return undefined;
  }, [location.key]);

  const context = useMemo(
    () => ({ notify, chat }),
    [notify, chat],
  );

  return (
    <AppContext.Provider value={context}>
      <a className="skip-link" href="#main">Перейти к содержанию</a>
      <div className="layout">
        <Sidebar />
        <MobileHeader />
        <main className="main" id="main" tabIndex={-1}>
          <div className="page">
            {!online && (
              <div className="notice offline" role="status">
                Нет подключения к интернету. Показаны данные, сохранённые при последнем обновлении.
              </div>
            )}
            {notice && <div className="notice" role="status">{notice}</div>}
            <Routes>
              <Route path="/" element={<Home />} />
              <Route path="/events" element={<Events />} />
              <Route path="/event/:id" element={<EventDetail />} />
              <Route path="/map" element={<MapPage />} />
              <Route path="/queries" element={<Queries />} />
              <Route path="/sources" element={<Sources />} />
              <Route path="/assistant" element={<Assistant />} />
              <Route path="/login" element={<Login mode="login" />} />
              <Route path="/register" element={<Login mode="register" />} />
              <Route path="/cabinet" element={<RequireAuth><Cabinet /></RequireAuth>} />
              <Route path="/cabinet/connect" element={<RequireAuth><Connect /></RequireAuth>} />
              <Route path="/admin" element={<RequireAuth><Admin /></RequireAuth>} />
              <Route path="*" element={<Home />} />
            </Routes>
          </div>
        </main>
        <BottomNav />
      </div>
    </AppContext.Provider>
  );
}

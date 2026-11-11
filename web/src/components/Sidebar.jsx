import { NavLink, useLocation } from 'react-router-dom';
import { useApp } from '../AppContext.jsx';
import ChatList from './ChatList.jsx';
import Icon from './Icon.jsx';
import { ADMIN_NAV, NAV, inCabinet } from '../nav.js';
import { useAuth } from '../auth.jsx';
import { formatDate, formatTime, useLive } from '../live.jsx';
import { useOnline } from '../pwa.js';
// временная вырезка из шаблона; заменить на официальный файл герба
import emblem from '../assets/emblem.png';

export function Brand() {
  return (
    <div className="brand">
      <img className="brand-mark" src={emblem} alt="" />
      <div>
        <div className="brand-name">Мониторинг СМИ</div>
        <div className="brand-sub">и запросов жителей</div>
      </div>
    </div>
  );
}

export function SystemStatus() {
  const online = useOnline();
  return (
    <div className="status-line">
      <span className={online ? 'status-dot' : 'status-dot off'} aria-hidden="true" />
      {online ? 'Система работает' : 'Нет подключения'}
    </div>
  );
}

export default function Sidebar() {
  const { loadedAt } = useLive();
  const lastUpdate = loadedAt ? `${formatTime(loadedAt)} ${formatDate(loadedAt)}` : 'загрузка...';
  const { pathname } = useLocation();
  const { chat } = useApp();
  const { user } = useAuth();
  const items = user?.is_admin ? [...NAV, ADMIN_NAV] : NAV;
  // карточка события относится к разделу «События»
  const inEvent = pathname.startsWith('/event/');
  // на странице ассистента под разделами идёт список разговоров, разделы остаются на месте
  const inAssistant = pathname === '/assistant';

  return (
    <aside className={inAssistant ? 'sidebar with-chats' : 'sidebar'}>
      <Brand />

      <nav className="nav" aria-label="Разделы">
        {items.map((item) => (
          <NavLink
            key={item.to}
            to={item.to}
            end={item.to === '/'}
            className={({ isActive }) =>
              isActive || (inEvent && item.to === '/events') || (item.to === '/cabinet' && inCabinet(pathname))
                ? 'active'
                : undefined}
          >
            <Icon name={item.icon} />
            {item.label}
          </NavLink>
        ))}
      </nav>

      {inAssistant && (
        <section className="sidebar-chats" aria-label="Разговоры">
          <ChatList onSelect={chat.selectChat} onNew={() => chat.startChat()} />
        </section>
      )}

      <div className="sidebar-status">
        <SystemStatus />
        <div>Последнее обновление</div>
        {/* время последней загрузки данных */}
        <div>{lastUpdate}</div>
        <div className="demo-note">Тестовая версия на настоящих данных.</div>
      </div>
    </aside>
  );
}

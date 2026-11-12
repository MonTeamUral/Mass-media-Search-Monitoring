import { NavLink, useLocation } from 'react-router-dom';
import { useApp } from '../AppContext.jsx';
import ChatList from './ChatList.jsx';
import Icon from './Icon.jsx';
import { ADMIN_NAV, NAV, inCabinet } from '../nav.js';
import { useAuth } from '../auth.jsx';
import { useOnline } from '../pwa.js';
// знак системы: герб России и волны сигнала, как он построен – web/brand
import logoMark from '../assets/logo-mark.png';

export function Brand() {
  return (
    <div className="brand">
      <img className="brand-mark" src={logoMark} alt="" />
      <div>
        <div className="brand-name">Мониторинг СМИ</div>
        <div className="brand-sub">и запросов жителей</div>
      </div>
    </div>
  );
}

// Показывается только без сети: когда все в порядке, надпись не нужна
export function SystemStatus() {
  const online = useOnline();
  if (online) return null;
  return (
    <div className="status-line">
      <span className="status-dot off" aria-hidden="true" />
      Нет подключения
    </div>
  );
}

export default function Sidebar() {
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
      </div>
    </aside>
  );
}

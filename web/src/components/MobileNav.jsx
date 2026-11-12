import { Link, useLocation } from 'react-router-dom';
import Icon from './Icon.jsx';
import { Brand, SystemStatus } from './Sidebar.jsx';
import { NAV, inCabinet } from '../nav.js';

// Шапка для телефона: показывается вместо бокового меню
export function MobileHeader() {
  return (
    <header className="mobile-header">
      <Brand />
      <SystemStatus />
    </header>
  );
}

// Нижнее меню для телефона: до него удобно дотянуться большим пальцем
export function BottomNav() {
  const { pathname } = useLocation();

  function isActive(item) {
    if (item.to === '/events') return pathname === '/events' || pathname.startsWith('/event/');
    if (item.to === '/cabinet') return inCabinet(pathname);
    return pathname === item.to;
  }

  return (
    <nav className="bottom-nav" aria-label="Разделы">
      {NAV.filter((item) => item.mobile !== false).map((item) => {
        const active = isActive(item);
        return (
          <Link
            key={item.to}
            to={item.to}
            className={active ? 'active' : undefined}
            aria-current={active ? 'page' : undefined}
          >
            <Icon name={item.icon} />
            {item.short || item.label}
          </Link>
        );
      })}
    </nav>
  );
}

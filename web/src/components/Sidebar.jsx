import { NavLink, useLocation } from 'react-router-dom';
import Icon from './Icon.jsx';
import { NAV, inCabinet } from '../nav.js';
import { formatDate, formatTime, useLive } from '../live.jsx';
import { useOnline } from '../pwa.js';
// временная вырезка из шаблона; заменить на официальный файл герба
import emblem from '../assets/emblem.png';

export function Brand() {
  return (
    <div className="brand">
      <img className="brand-mark" src={emblem} alt="" />
      <div>
        <div className="brand-name">Минэкономики</div>
        <div className="brand-sub">Мониторинг СМИ и запросов</div>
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
  // карточка события относится к разделу «События»
  const inEvent = pathname.startsWith('/event/');

  return (
    <aside className="sidebar">
      <Brand />

      <nav className="nav" aria-label="Разделы">
        {NAV.map((item) => (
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

      <div className="sidebar-status">
        <SystemStatus />
        <div>Последнее обновление</div>
        {/* ТЕСТОВАЯ ВЕРСИЯ: время последней загрузки настоящих данных */}
        <div>{lastUpdate}</div>
        <div className="demo-note">Тестовая версия на настоящих данных.</div>
      </div>
    </aside>
  );
}

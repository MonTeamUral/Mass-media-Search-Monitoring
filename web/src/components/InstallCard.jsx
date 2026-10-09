import Icon from './Icon.jsx';
import { useInstall } from '../pwa.js';

// Показывается, только когда браузер готов установить приложение
export default function InstallCard() {
  const install = useInstall();
  if (!install) return null;

  return (
    <div className="card">
      <h2 className="h-small">Приложение</h2>
      <p className="muted">
        Установите приложение, чтобы открывать его с главного экрана и смотреть последнюю сводку без интернета.
      </p>
      <div className="btn-row">
        <button className="btn" onClick={install}>
          <Icon name="download" /> Установить приложение
        </button>
      </div>
    </div>
  );
}

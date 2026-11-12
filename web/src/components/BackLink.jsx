import { Link, useLocation, useNavigate } from 'react-router-dom';
import Icon from './Icon.jsx';

// «Назад» возвращает туда, откуда пришли (лента, главная, ассистент) и на то же место списка.
// Если страницу открыли по ссылке и возвращаться некуда – ведет на fallback
export default function BackLink({ fallback, fallbackLabel }) {
  const location = useLocation();
  const navigate = useNavigate();
  // у первой открытой страницы ключ «default»: в истории приложения до нее ничего нет
  if (location.key === 'default') {
    return <Link className="back-link" to={fallback}><Icon name="arrowLeft" /> {fallbackLabel}</Link>;
  }
  return (
    <button type="button" className="back-link" onClick={() => navigate(-1)}>
      <Icon name="arrowLeft" /> Назад
    </button>
  );
}

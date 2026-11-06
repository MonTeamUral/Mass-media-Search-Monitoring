import { useEffect, useMemo, useState } from 'react';
import Icon from './Icon.jsx';

const PADDING = 12;

// Карта субъектов РФ в окне поверх страницы (#30, п.4): кнопка федерального округа приближает его, клик
// по региону выбирает или снимает его. Контуры – src/assets/russia-regions.json (web/scripts/build_region_map.py),
// грузятся только при открытии карты. Список с поиском (RegionPicker) остается основным способом выбора.
export default function RegionMap({ regions, value, onChange, myRegion, onClose }) {
  const [map, setMap] = useState(null);
  const [error, setError] = useState(false);
  const [district, setDistrict] = useState('');
  const [hover, setHover] = useState(null);

  useEffect(() => {
    let cancelled = false;
    import('../assets/russia-regions.json')
      .then((module) => !cancelled && setMap(module.default))
      .catch(() => !cancelled && setError(true));
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    const onKey = (event) => event.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  const info = useMemo(() => Object.fromEntries(regions.map((region) => [region.code, region])), [regions]);
  const districts = useMemo(
    () => [...new Set(regions.map((region) => region.federal_district))].sort((a, b) => a.localeCompare(b, 'ru')),
    [regions],
  );

  // видимая часть карты: вся Россия или рамка регионов выбранного округа
  const viewBox = useMemo(() => {
    if (!map) return '0 0 1000 600';
    const boxes = map.regions.filter((region) => !district || info[region.code]?.federal_district === district).map((region) => region.box);
    if (!district || !boxes.length) return `0 0 ${map.width} ${map.height}`;
    const minX = Math.min(...boxes.map((box) => box[0])) - PADDING;
    const minY = Math.min(...boxes.map((box) => box[1])) - PADDING;
    const maxX = Math.max(...boxes.map((box) => box[2])) + PADDING;
    const maxY = Math.max(...boxes.map((box) => box[3])) + PADDING;
    return `${minX} ${minY} ${maxX - minX} ${maxY - minY}`;
  }, [map, district, info]);

  function toggle(code) {
    onChange(value.includes(code) ? value.filter((item) => item !== code) : [...value, code]);
  }

  function className(code) {
    const classes = ['map-region'];
    if (value.includes(code)) classes.push('selected');
    if (code === myRegion) classes.push('mine');
    if (district && info[code]?.federal_district !== district) classes.push('faded');
    return classes.join(' ');
  }

  return (
    <div className="map-dialog" role="dialog" aria-modal="true" aria-labelledby="map-title" onClick={onClose}>
      <div className="map-card" onClick={(event) => event.stopPropagation()}>
        <div className="filter-head">
          <h2 className="h-small" id="map-title">Регионы на карте</h2>
          <button type="button" className="icon-btn" aria-label="Закрыть карту" onClick={onClose}>
            <Icon name="close" />
          </button>
        </div>

        <div className="map-body">
          <div className="pills" role="group" aria-label="Федеральный округ">
            <button type="button" aria-pressed={!district} onClick={() => setDistrict('')}>Вся Россия</button>
            {districts.map((name) => (
              <button type="button" aria-pressed={district === name} onClick={() => setDistrict(name)} key={name}>
                {name}
              </button>
            ))}
          </div>

          <div className="map-frame">
            {error && <p className="muted">Не удалось загрузить карту. Выберите регион из списка.</p>}
            {!map && !error && <p className="muted">Загружаем карту...</p>}
            {map && (
              <svg viewBox={viewBox} className="map-svg" role="img" aria-label="Карта субъектов Российской Федерации">
                {map.regions.map((region) => (
                  <path
                    key={region.code}
                    d={region.d}
                    className={className(region.code)}
                    onClick={() => toggle(region.code)}
                    onMouseEnter={() => setHover(region.code)}
                    onMouseLeave={() => setHover((current) => (current === region.code ? null : current))}
                  >
                    <title>{info[region.code]?.name || region.code}</title>
                  </path>
                ))}
              </svg>
            )}
          </div>

          <p className="small muted map-hint">
            {hover
              ? `${info[hover]?.name || hover}: ${value.includes(hover) ? 'нажмите, чтобы убрать' : 'нажмите, чтобы выбрать'}`
              : 'Выберите округ, чтобы приблизить его, и нажмите на регион. Выбрано регионов: ' + value.length + '.'}
          </p>
          <div className="tags">
            {value.map((code) => (
              <button type="button" className="chip" aria-label={`Убрать: ${info[code]?.name || code}`} onClick={() => toggle(code)} key={code}>
                {info[code]?.name || code} <Icon name="close" />
              </button>
            ))}
          </div>
        </div>

        <div className="filter-foot">
          <button type="button" className="btn" onClick={() => onChange([])}>Снять все</button>
          <button type="button" className="btn btn-primary" onClick={onClose}>Готово</button>
        </div>
        <p className="map-credit">Контуры: © участники OpenStreetMap, ODbL</p>
      </div>
    </div>
  );
}

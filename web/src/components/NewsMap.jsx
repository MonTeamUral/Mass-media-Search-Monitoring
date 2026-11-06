import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { formatDate, formatTime, scoreBand } from '../live.jsx';

// размер точки и шаг спирали на экране, в пикселях: при приближении точки не растут
const POINT_RADIUS = 9;
const SPACING = 2.15;
// угол золотого сечения: точки одного региона ложатся спиралью без наложений
const GOLDEN_ANGLE = Math.PI * (3 - Math.sqrt(5));
const PADDING = 20;
// приближение: во сколько раз можно увеличить карту, шаг кнопок и чувствительность колесика
const MAX_ZOOM = 30;
const BUTTON_STEP = 1.6;
const WHEEL_SPEED = 0.0015;
// сдвиг пальца или мыши меньше этого – нажатие, а не перетаскивание
const DRAG_THRESHOLD = 4;

// Карта событий на главной: статьи периода точками в своих регионах (#30, п.13). Число и цвет точки – приоритет
// для меня, точки одной статьи в нескольких регионах связаны пунктиром. Наведение (на телефоне – касание)
// показывает заголовок, нажатие открывает статью. Карту можно приближать колесиком, двумя пальцами и кнопками
// и двигать перетаскиванием. Контуры – src/assets/russia-regions.json.
export default function NewsMap({ items, regions, myRegion, summary, loading }) {
  const [map, setMap] = useState(null);
  const [district, setDistrict] = useState('');
  // видимая часть карты в ее единицах: {x, y, w, h}, пропорции как у всей карты
  const [view, setView] = useState(null);
  // статья под курсором или выбранная касанием: {id, x, y}
  const [active, setActive] = useState(null);
  const [width, setWidth] = useState(0);
  const frame = useRef(null);
  const svg = useRef(null);
  // касания и перетаскивание: указатели на карте и начало жеста
  const pointers = useRef(new Map());
  const gesture = useRef(null);
  const navigate = useNavigate();

  useEffect(() => {
    let cancelled = false;
    import('../assets/russia-regions.json').then((module) => !cancelled && setMap(module.default));
    return () => { cancelled = true; };
  }, []);

  // ширина карты на экране: сразу при показе и потом при каждом изменении
  useLayoutEffect(() => {
    if (!frame.current) return undefined;
    setWidth(frame.current.getBoundingClientRect().width);
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width));
    observer.observe(frame.current);
    return () => observer.disconnect();
  }, []);

  const info = useMemo(() => Object.fromEntries(regions.map((region) => [region.code, region])), [regions]);
  const districts = useMemo(
    () => [...new Set(regions.map((region) => region.federal_district))].sort((a, b) => a.localeCompare(b, 'ru')),
    [regions],
  );

  // видимая часть с пропорциями карты, не меньше 1/MAX_ZOOM и не больше всей карты, центр – на карте
  const fit = useCallback((next) => {
    if (!map) return next;
    const ratio = map.height / map.width;
    const w = Math.min(Math.max(next.w, map.width / MAX_ZOOM), map.width);
    const h = w * ratio;
    const cx = Math.min(Math.max(next.x + next.w / 2, 0), map.width);
    const cy = Math.min(Math.max(next.y + next.h / 2, 0), map.height);
    return { x: cx - w / 2, y: cy - h / 2, w, h };
  }, [map]);

  // рамка округа или вся карта, растянутая до пропорций карты
  const home = useMemo(() => {
    if (!map) return null;
    const boxes = district
      ? map.regions.filter((region) => info[region.code]?.federal_district === district).map((region) => region.box)
      : [];
    if (!boxes.length) return { x: 0, y: 0, w: map.width, h: map.height };
    const minX = Math.min(...boxes.map((box) => box[0])) - PADDING;
    const minY = Math.min(...boxes.map((box) => box[1])) - PADDING;
    const maxX = Math.max(...boxes.map((box) => box[2])) + PADDING;
    const maxY = Math.max(...boxes.map((box) => box[3])) + PADDING;
    const ratio = map.height / map.width;
    const w = Math.max(maxX - minX, (maxY - minY) / ratio);
    return fit({ x: (minX + maxX - w) / 2, y: (minY + maxY - w * ratio) / 2, w, h: w * ratio });
  }, [map, district, info, fit]);

  useEffect(() => { if (home) setView(home); }, [home]);

  const current = view || home || { x: 0, y: 0, w: 1000, h: 540 };
  // единиц карты в одном пикселе экрана
  const unit = width ? current.w / width : 1;
  const radius = POINT_RADIUS * unit;

  // точка экрана в единицах карты
  const toMap = useCallback((clientX, clientY, base = current) => {
    const rect = svg.current.getBoundingClientRect();
    return [base.x + ((clientX - rect.left) / rect.width) * base.w, base.y + ((clientY - rect.top) / rect.height) * base.h];
  }, [current]);

  // приблизить в factor раз так, чтобы точка (mx, my) карты осталась на месте
  const zoomAt = useCallback((factor, mx, my, base) => {
    setView((now) => {
      const from = base || now;
      const w = from.w / factor;
      return fit({ x: mx - ((mx - from.x) * w) / from.w, y: my - ((my - from.y) * w) / from.w, w, h: (w * from.h) / from.w });
    });
  }, [fit]);

  // колесико: обработчик не пассивный, чтобы страница не прокручивалась вместе с картой. Когда карта
  // уже целиком и колесико отдаляет, прокручивается страница
  useEffect(() => {
    const element = svg.current;
    if (!element || !map) return undefined;
    const onWheel = (event) => {
      const factor = Math.exp(-event.deltaY * WHEEL_SPEED);
      if (factor < 1 && view && view.w >= map.width) return;
      event.preventDefault();
      const rect = element.getBoundingClientRect();
      const base = view || home;
      zoomAt(factor, base.x + ((event.clientX - rect.left) / rect.width) * base.w, base.y + ((event.clientY - rect.top) / rect.height) * base.h);
    };
    element.addEventListener('wheel', onWheel, { passive: false });
    return () => element.removeEventListener('wheel', onWheel);
  }, [map, view, home, zoomAt]);

  function startGesture() {
    const list = [...pointers.current.values()];
    if (list.length === 1) {
      gesture.current = { mode: 'pan', start: list[0], view: current, moved: false };
    } else if (list.length === 2) {
      const [a, b] = list;
      gesture.current = {
        mode: 'pinch',
        distance: Math.hypot(a.x - b.x, a.y - b.y),
        middle: toMap((a.x + b.x) / 2, (a.y + b.y) / 2),
        view: current,
        moved: true,
      };
    }
  }

  function onPointerDown(event) {
    svg.current.setPointerCapture(event.pointerId);
    pointers.current.set(event.pointerId, { x: event.clientX, y: event.clientY });
    startGesture();
  }

  function onPointerMove(event) {
    if (!pointers.current.has(event.pointerId) || !gesture.current) return;
    pointers.current.set(event.pointerId, { x: event.clientX, y: event.clientY });
    const now = gesture.current;
    const rect = svg.current.getBoundingClientRect();
    if (now.mode === 'pan') {
      const dx = event.clientX - now.start.x;
      const dy = event.clientY - now.start.y;
      if (!now.moved && Math.hypot(dx, dy) < DRAG_THRESHOLD) return;
      now.moved = true;
      setView(fit({ ...now.view, x: now.view.x - (dx / rect.width) * now.view.w, y: now.view.y - (dy / rect.height) * now.view.h }));
    } else if (now.mode === 'pinch' && pointers.current.size === 2) {
      const [a, b] = [...pointers.current.values()];
      const distance = Math.hypot(a.x - b.x, a.y - b.y);
      if (now.distance > 0) zoomAt(distance / now.distance, now.middle[0], now.middle[1], now.view);
    }
  }

  function onPointerUp(event) {
    const now = gesture.current;
    pointers.current.delete(event.pointerId);
    // нажатие на пустое место карты закрывает подсказку
    if (now && now.mode === 'pan' && !now.moved) setActive(null);
    gesture.current = null;
    if (pointers.current.size) startGesture();
  }

  // точки: у каждой статьи – по точке в каждом ее регионе, в регионе важные ближе к центру
  const { points, links } = useMemo(() => {
    if (!map) return { points: [], links: [] };
    const centers = Object.fromEntries(map.regions.map((region) => [region.code, region.c]));
    const byRegion = {};
    items.forEach((item) => item.regions.forEach((code) => {
      if (centers[code]) (byRegion[code] ||= []).push(item);
    }));
    const placed = [];
    Object.entries(byRegion).forEach(([code, list]) => {
      const [cx, cy] = centers[code];
      list.forEach((item, index) => {
        const distance = SPACING * radius * Math.sqrt(index);
        const angle = index * GOLDEN_ANGLE;
        placed.push({ key: `${item.id}-${code}`, item, code, x: cx + distance * Math.cos(angle), y: cy + distance * Math.sin(angle) });
      });
    });
    const byItem = {};
    placed.forEach((point) => (byItem[point.item.id] ||= []).push(point));
    const lines = Object.entries(byItem)
      .filter(([, list]) => list.length > 1)
      .map(([id, list]) => ({ id: Number(id), points: list.map((point) => `${point.x.toFixed(1)},${point.y.toFixed(1)}`).join(' ') }));
    // важные точки рисуются последними, поверх остальных
    placed.sort((a, b) => (a.item.my_priority_score ?? 0) - (b.item.my_priority_score ?? 0));
    return { points: placed, links: lines };
  }, [map, items, radius]);

  const activeItem = active && items.find((item) => item.id === active.id);

  function show(point) {
    setActive({ id: point.item.id, x: point.x, y: point.y });
  }

  // мышью: нажатие открывает статью; касанием: первое показывает заголовок, второе открывает
  function press(event, point) {
    event.stopPropagation();
    if (event.pointerType === 'mouse' || (active && active.id === point.item.id)) {
      navigate(`/event/${point.item.id}`);
    } else {
      show(point);
    }
  }

  const center = () => [current.x + current.w / 2, current.y + current.h / 2];
  const zoomed = map && current.w < map.width - 1;
  const inView = active && active.x >= current.x && active.x <= current.x + current.w
    && active.y >= current.y && active.y <= current.y + current.h;
  const tooltipStyle = inView ? {
    left: `${((active.x - current.x) / current.w) * 100}%`,
    top: `${((active.y - current.y) / current.h) * 100}%`,
  } : null;

  return (
    <div className="news-map">
      <div className="pills" role="group" aria-label="Федеральный округ на карте">
        <button type="button" aria-pressed={!district} onClick={() => { setDistrict(''); if (home && !district) setView(home); }}>
          Вся Россия
        </button>
        {districts.map((name) => (
          <button
            type="button"
            aria-pressed={district === name}
            onClick={() => (district === name && home ? setView(home) : setDistrict(name))}
            key={name}
          >
            {name}
          </button>
        ))}
      </div>

      <div className="news-map-frame" ref={frame}>
        {!map && <p className="muted news-map-empty">Загружаем карту...</p>}
        {map && (
          <svg
            ref={svg}
            viewBox={`${current.x} ${current.y} ${current.w} ${current.h}`}
            className="map-svg news-map-svg"
            role="group"
            aria-label="Карта событий по регионам"
            onPointerDown={onPointerDown}
            onPointerMove={onPointerMove}
            onPointerUp={onPointerUp}
            onPointerCancel={onPointerUp}
          >
            {map.regions.map((region) => (
              <path
                key={region.code}
                d={region.d}
                className={region.code === myRegion ? 'news-map-region mine' : 'news-map-region'}
              >
                <title>{info[region.code]?.name || region.code}</title>
              </path>
            ))}
            {links.map((link) => (
              <polyline
                key={link.id}
                points={link.points}
                className={active && active.id !== link.id ? 'news-map-link faded' : active ? 'news-map-link active' : 'news-map-link'}
              />
            ))}
            {points.map((point) => {
              const score = point.item.my_priority_score;
              const faded = active && active.id !== point.item.id;
              return (
                <g
                  key={point.key}
                  className={`news-map-point point-${score ? scoreBand(score) : 'none'}${faded ? ' faded' : ''}`}
                  role="link"
                  tabIndex={0}
                  aria-label={`${point.item.title}. Приоритет ${score ?? 'не посчитан'}`}
                  onPointerEnter={(event) => event.pointerType === 'mouse' && !gesture.current?.moved && show(point)}
                  onPointerLeave={(event) => event.pointerType === 'mouse' && setActive(null)}
                  onPointerDown={(event) => event.stopPropagation()}
                  onClick={(event) => press(event.nativeEvent, point)}
                  onFocus={() => show(point)}
                  onBlur={() => setActive(null)}
                  onKeyDown={(event) => event.key === 'Enter' && navigate(`/event/${point.item.id}`)}
                >
                  <circle cx={point.x} cy={point.y} r={radius} />
                  <text x={point.x} y={point.y} dy="0.35em" fontSize={radius * 1.05}>{score ?? '–'}</text>
                </g>
              );
            })}
          </svg>
        )}
        {map && (
          <div className="news-map-zoom" role="group" aria-label="Масштаб карты">
            <button type="button" className="icon-btn" aria-label="Приблизить" onClick={() => zoomAt(BUTTON_STEP, ...center())}>+</button>
            <button type="button" className="icon-btn" aria-label="Отдалить" disabled={!zoomed} onClick={() => zoomAt(1 / BUTTON_STEP, ...center())}>−</button>
            <button type="button" className="icon-btn" aria-label="Показать все" title="Показать все" onClick={() => home && setView(home)}>⤢</button>
          </div>
        )}
        {activeItem && tooltipStyle && (
          <div className="news-map-tooltip" style={tooltipStyle} onPointerDown={(event) => event.stopPropagation()}>
            <div className="news-map-tooltip-title">{activeItem.title}</div>
            <div className="small muted">
              {activeItem.source}, {formatDate(new Date(activeItem.published_at))}, {formatTime(new Date(activeItem.published_at))}
            </div>
            <div className="small muted">
              Приоритет для вас {activeItem.my_priority_score ?? '–'} из 10
              {activeItem.priority_score && activeItem.priority_score !== activeItem.my_priority_score
                && `, для всех ${activeItem.priority_score}`}
              . {activeItem.regions.map((code) => info[code]?.name || code).join(', ')}
            </div>
            <Link className="news-map-open" to={`/event/${activeItem.id}`}>Открыть статью</Link>
          </div>
        )}
      </div>

      <div className="news-map-legend small muted">
        <span><i className="dot point-high" /> от 7</span>
        <span><i className="dot point-medium" /> 4–6</span>
        <span><i className="dot point-low" /> 1–3</span>
        <span><i className="dash" /> одна статья в нескольких регионах</span>
        <span><i className="dot mine" /> ваш регион</span>
      </div>
      <p className="small muted news-map-note">
        {loading ? 'Загружаем статьи...' : (
          <>
            Число в кружке – приоритет статьи для вас. Приближайте карту колесиком мыши, двумя пальцами или
            кнопками, двигайте перетаскиванием.
            {' '}На карте {summary.shown < summary.withRegions
              ? `${summary.shown} самых важных статей из ${summary.withRegions} с регионами`
              : `статей с регионами: ${summary.withRegions}`}.
            {summary.withoutRegion > 0 && ` Еще ${summary.withoutRegion} без региона: новости всей страны и о загранице.`}
          </>
        )}
      </p>
    </div>
  );
}

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { fetchMap, formatDate, formatTime, scoreBand, useLive } from '../live.jsx';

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
// в подсказке группы – столько самых важных статей
const CLUSTER_PREVIEW = 3;
// на узком экране (телефон) карта сразу показывает федеральный округ моего региона: вся Россия там слишком мелкая
const NARROW = 600;

const SCORES = [{ id: 0, label: 'Любой' }, { id: 4, label: 'от 4' }, { id: 7, label: 'от 7' }];
const KINDS = [
  { id: 'mine', label: 'Мой', hint: 'с учетом вашего региона' },
  { id: 'general', label: 'Общий', hint: 'для всей страны, без учета региона' },
];

// Карта событий на главной (#30, п.13). Статья – точка в своем первом регионе (где произошло событие), число и
// цвет – приоритет (мой или общий). Если статья касается и других регионов, у точки фиолетовое кольцо, а при
// наведении или касании к этим регионам идут стрелки. Если точки региона при текущем масштабе в нем не
// помещаются, регион показывает одну метку группы: наибольший приоритет и число статей. Карту можно
// приближать колесиком, двумя пальцами и кнопками и двигать перетаскиванием. Контуры – russia-regions.json.
export default function NewsMap({ filter, regions, myRegion }) {
  const live = useLive();
  const [map, setMap] = useState(null);
  const [minScore, setMinScore] = useState(0);
  const [kind, setKind] = useState('mine');
  const [data, setData] = useState({ items: [], withRegions: 0, withoutRegion: 0, loading: true });
  const [district, setDistrict] = useState('');
  // видимая часть карты в ее единицах: {x, y, w, h}, пропорции как у всей карты
  const [view, setView] = useState(null);
  // под курсором или выбрано касанием: {kind: 'item', id, code, x, y} или {kind: 'cluster', code, x, y}
  const [active, setActive] = useState(null);
  const [width, setWidth] = useState(0);
  const frame = useRef(null);
  const svg = useRef(null);
  // касания и перетаскивание: указатели на карте и начало жеста
  const pointers = useRef(new Map());
  const gesture = useRef(null);
  // округ по умолчанию выбирается один раз, дальше – как выберет пользователь
  const districtChosen = useRef(false);
  const navigate = useNavigate();

  useEffect(() => {
    let cancelled = false;
    import('../assets/russia-regions.json').then((module) => !cancelled && setMap(module.default));
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    if (!live.version) return undefined;
    let cancelled = false;
    setData((current) => ({ ...current, loading: true }));
    fetchMap({ ...filter, minScore: minScore || undefined, scoreKind: kind })
      .then((result) => !cancelled && setData({ ...result, loading: false }))
      .catch(() => !cancelled && setData((current) => ({ ...current, loading: false })));
    return () => { cancelled = true; };
  }, [filter, minScore, kind, live.version]);

  // ширина карты на экране: сразу при показе и потом при каждом изменении
  useLayoutEffect(() => {
    if (!frame.current) return undefined;
    setWidth(frame.current.getBoundingClientRect().width);
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width));
    observer.observe(frame.current);
    return () => observer.disconnect();
  }, []);

  const info = useMemo(() => Object.fromEntries(regions.map((region) => [region.code, region])), [regions]);
  const shapes = useMemo(() => (map ? Object.fromEntries(map.regions.map((region) => [region.code, region])) : {}), [map]);
  const districts = useMemo(
    () => [...new Set(regions.map((region) => region.federal_district))].sort((a, b) => a.localeCompare(b, 'ru')),
    [regions],
  );
  useEffect(() => {
    if (districtChosen.current || !width || !info[myRegion]) return;
    districtChosen.current = true;
    if (width < NARROW) setDistrict(info[myRegion].federal_district);
  }, [width, info, myRegion]);

  const scoreOf = useCallback((item) => (kind === 'general' ? item.priority_score : item.my_priority_score), [kind]);
  const regionName = (code) => info[code]?.name || code;

  // видимая часть с пропорциями карты, не меньше 1/MAX_ZOOM и не больше всей карты, центр – на карте
  const fit = useCallback((next) => {
    if (!map) return next;
    const w = Math.min(Math.max(next.w, map.width / MAX_ZOOM), map.width);
    const cx = Math.min(Math.max(next.x + next.w / 2, 0), map.width);
    const cy = Math.min(Math.max(next.y + next.h / 2, 0), map.height);
    const h = (w * map.height) / map.width;
    return { x: cx - w / 2, y: cy - h / 2, w, h };
  }, [map]);

  // рамка [minX, minY, maxX, maxY] с отступом, растянутая до пропорций карты
  const boxView = useCallback(([minX, minY, maxX, maxY]) => {
    const ratio = map.height / map.width;
    const w = Math.max(maxX - minX + 2 * PADDING, (maxY - minY + 2 * PADDING) / ratio);
    return fit({ x: (minX + maxX - w) / 2, y: (minY + maxY - w * ratio) / 2, w, h: w * ratio });
  }, [map, fit]);

  // рамка округа или вся карта
  const home = useMemo(() => {
    if (!map) return null;
    const boxes = district ? map.regions.filter((region) => info[region.code]?.federal_district === district).map((region) => region.box) : [];
    if (!boxes.length) return { x: 0, y: 0, w: map.width, h: map.height };
    return boxView([
      Math.min(...boxes.map((box) => box[0])), Math.min(...boxes.map((box) => box[1])),
      Math.max(...boxes.map((box) => box[2])), Math.max(...boxes.map((box) => box[3])),
    ]);
  }, [map, district, info, boxView]);

  useEffect(() => { if (home) setView(home); }, [home]);

  const current = view || home || { x: 0, y: 0, w: 1000, h: 540 };
  // единиц карты в одном пикселе экрана
  const unit = width ? current.w / width : 1;
  const radius = POINT_RADIUS * unit;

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
      const base = view || home;
      if (factor < 1 && base.w >= map.width) return;
      event.preventDefault();
      const rect = element.getBoundingClientRect();
      zoomAt(factor, base.x + ((event.clientX - rect.left) / rect.width) * base.w, base.y + ((event.clientY - rect.top) / rect.height) * base.h);
    };
    element.addEventListener('wheel', onWheel, { passive: false });
    return () => element.removeEventListener('wheel', onWheel);
  }, [map, view, home, zoomAt]);

  function toMap(clientX, clientY, base) {
    const rect = svg.current.getBoundingClientRect();
    return [base.x + ((clientX - rect.left) / rect.width) * base.w, base.y + ((clientY - rect.top) / rect.height) * base.h];
  }

  function startGesture() {
    const list = [...pointers.current.values()];
    if (list.length === 1) {
      gesture.current = { mode: 'pan', start: list[0], view: current, moved: false };
    } else if (list.length === 2) {
      const [a, b] = list;
      gesture.current = {
        mode: 'pinch',
        distance: Math.hypot(a.x - b.x, a.y - b.y),
        middle: toMap((a.x + b.x) / 2, (a.y + b.y) / 2, current),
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

  // Статья – одна точка в первом регионе. Регион, точки которого в нем не помещаются, – одна метка группы
  const { points, clusters } = useMemo(() => {
    if (!map) return { points: [], clusters: [] };
    const byRegion = {};
    data.items.forEach((item) => {
      const code = item.regions.find((region) => shapes[region]);
      if (code) (byRegion[code] ||= []).push(item);
    });
    const placed = [];
    const groups = [];
    Object.entries(byRegion).forEach(([code, list]) => {
      const sorted = [...list].sort((a, b) => (scoreOf(b) ?? 0) - (scoreOf(a) ?? 0));
      const { c: [cx, cy], box } = shapes[code];
      const room = Math.min(box[2] - box[0], box[3] - box[1]) / 2;
      const spread = SPACING * radius * Math.sqrt(sorted.length - 1) + radius;
      if (sorted.length > 1 && spread > room) {
        groups.push({ code, x: cx, y: cy, items: sorted, top: scoreOf(sorted[0]) });
        return;
      }
      sorted.forEach((item, index) => {
        const distance = SPACING * radius * Math.sqrt(index);
        const angle = index * GOLDEN_ANGLE;
        placed.push({ item, code, x: cx + distance * Math.cos(angle), y: cy + distance * Math.sin(angle) });
      });
    });
    // важные точки рисуются последними, поверх остальных
    placed.sort((a, b) => (scoreOf(a.item) ?? 0) - (scoreOf(b.item) ?? 0));
    return { points: placed, clusters: groups };
  }, [map, data.items, shapes, radius, scoreOf]);

  const activeItem = active?.kind === 'item' ? data.items.find((item) => item.id === active.id) : null;
  const activeCluster = active?.kind === 'cluster' ? clusters.find((cluster) => cluster.code === active.code) : null;
  // регионы, на которые влияет выбранная статья, кроме того, где стоит ее точка
  const affected = activeItem ? activeItem.regions.filter((code) => code !== active.code && shapes[code]) : [];

  function showItem(point) {
    setActive({ kind: 'item', id: point.item.id, code: point.code, x: point.x, y: point.y });
  }

  function showCluster(cluster) {
    setActive({ kind: 'cluster', code: cluster.code, x: cluster.x, y: cluster.y });
  }

  function zoomToRegion(code) {
    setActive(null);
    setView(boxView(shapes[code].box));
  }

  // мышью нажатие сразу действует (открыть статью, приблизить группу); касанием первое показывает подсказку
  function press(event, isActive, act, reveal) {
    event.stopPropagation();
    if (event.pointerType === 'mouse' || isActive) act();
    else reveal();
  }

  const hoverHandlers = (reveal) => ({
    onPointerEnter: (event) => event.pointerType === 'mouse' && !gesture.current?.moved && reveal(),
    onPointerLeave: (event) => event.pointerType === 'mouse' && setActive(null),
    onPointerDown: (event) => event.stopPropagation(),
  });

  const center = () => [current.x + current.w / 2, current.y + current.h / 2];
  const zoomed = map && current.w < map.width - 1;
  const inView = active && active.x >= current.x && active.x <= current.x + current.w
    && active.y >= current.y && active.y <= current.y + current.h;
  const tooltipStyle = inView ? {
    left: `${((active.x - current.x) / current.w) * 100}%`,
    top: `${((active.y - current.y) / current.h) * 100}%`,
  } : null;
  const kindLabel = kind === 'general' ? 'общий' : 'для вас';

  return (
    <div className="news-map">
      <div className="news-map-toolbar">
        <div className="segmented" role="group" aria-label="Приоритет на карте">
          {SCORES.map((item) => (
            <button type="button" aria-pressed={minScore === item.id} onClick={() => setMinScore(item.id)} key={item.id}>
              {item.label}
            </button>
          ))}
        </div>
        <div className="segmented" role="group" aria-label="Какой приоритет показывать">
          {KINDS.map((item) => (
            <button type="button" aria-pressed={kind === item.id} title={item.hint} onClick={() => setKind(item.id)} key={item.id}>
              {item.label}
            </button>
          ))}
        </div>
      </div>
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
            <defs>
              <marker id="news-map-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerUnits="userSpaceOnUse"
                markerWidth={radius * 1.3} markerHeight={radius * 1.3} orient="auto">
                <path d="M0,0L10,5L0,10z" className="news-map-arrowhead" />
              </marker>
            </defs>
            {map.regions.map((region) => {
              const classes = ['news-map-region'];
              if (region.code === myRegion) classes.push('mine');
              if (affected.includes(region.code)) classes.push('affected');
              return (
                <path key={region.code} d={region.d} className={classes.join(' ')}>
                  <title>{regionName(region.code)}</title>
                </path>
              );
            })}

            {activeItem && affected.map((code) => {
              const [tx, ty] = shapes[code].c;
              const length = Math.hypot(tx - active.x, ty - active.y) || 1;
              // стрелка начинается у края точки
              const sx = active.x + ((tx - active.x) / length) * radius * 1.4;
              const sy = active.y + ((ty - active.y) / length) * radius * 1.4;
              return (
                <g key={code}>
                  <line x1={sx} y1={sy} x2={tx} y2={ty} className="news-map-arrow" markerEnd="url(#news-map-arrow)" />
                  <circle cx={tx} cy={ty} r={radius * 0.45} className="news-map-target" />
                </g>
              );
            })}

            {clusters.map((cluster) => {
              const isActive = active?.kind === 'cluster' && active.code === cluster.code;
              const faded = active && !isActive;
              const r = radius * 1.45;
              const count = String(cluster.items.length);
              const badgeWidth = radius * (1.2 + 0.55 * count.length);
              return (
                <g
                  key={`cluster-${cluster.code}`}
                  className={`news-map-cluster point-${cluster.top ? scoreBand(cluster.top) : 'none'}${faded ? ' faded' : ''}`}
                  role="button"
                  tabIndex={0}
                  aria-label={`${regionName(cluster.code)}: статей ${count}, наибольший приоритет ${cluster.top ?? 'не посчитан'}. Приблизить`}
                  {...hoverHandlers(() => showCluster(cluster))}
                  onClick={(event) => press(event.nativeEvent, isActive, () => zoomToRegion(cluster.code), () => showCluster(cluster))}
                  onFocus={() => showCluster(cluster)}
                  onBlur={() => setActive(null)}
                  onKeyDown={(event) => event.key === 'Enter' && zoomToRegion(cluster.code)}
                >
                  <circle cx={cluster.x} cy={cluster.y} r={r * 1.3} className="news-map-cluster-halo" />
                  <circle cx={cluster.x} cy={cluster.y} r={r} />
                  <text x={cluster.x} y={cluster.y} dy="0.35em" fontSize={r * 0.95}>{cluster.top ?? '–'}</text>
                  <g className="news-map-count">
                    <rect x={cluster.x + r * 0.55} y={cluster.y - r * 1.55} width={badgeWidth} height={radius * 1.3} rx={radius * 0.65} />
                    <text x={cluster.x + r * 0.55 + badgeWidth / 2} y={cluster.y - r * 1.55 + radius * 0.65} dy="0.35em" fontSize={radius * 0.95}>
                      {count}
                    </text>
                  </g>
                </g>
              );
            })}

            {points.map((point) => {
              const score = scoreOf(point.item);
              const isActive = active?.kind === 'item' && active.id === point.item.id;
              const faded = active && !isActive;
              const linked = point.item.regions.filter((code) => shapes[code]).length > 1;
              return (
                <g
                  key={point.item.id}
                  className={`news-map-point point-${score ? scoreBand(score) : 'none'}${faded ? ' faded' : ''}`}
                  role="link"
                  tabIndex={0}
                  aria-label={`${point.item.title}. Приоритет ${score ?? 'не посчитан'}`}
                  {...hoverHandlers(() => showItem(point))}
                  onClick={(event) => press(event.nativeEvent, isActive, () => navigate(`/event/${point.item.id}`), () => showItem(point))}
                  onFocus={() => showItem(point)}
                  onBlur={() => setActive(null)}
                  onKeyDown={(event) => event.key === 'Enter' && navigate(`/event/${point.item.id}`)}
                >
                  {linked && <circle cx={point.x} cy={point.y} r={radius * 1.35} className="news-map-ring" />}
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
              Приоритет для вас {activeItem.my_priority_score ?? '–'}, общий {activeItem.priority_score ?? '–'} из 10
            </div>
            <div className="small">Событие: {regionName(active.code)}</div>
            {affected.length > 0 && (
              <div className="small news-map-affects">Влияет также на: {affected.map(regionName).join(', ')}</div>
            )}
            <Link className="news-map-open" to={`/event/${activeItem.id}`}>Открыть статью</Link>
          </div>
        )}
        {activeCluster && tooltipStyle && (
          <div className="news-map-tooltip" style={tooltipStyle} onPointerDown={(event) => event.stopPropagation()}>
            <div className="news-map-tooltip-title">{regionName(activeCluster.code)}: статей {activeCluster.items.length}</div>
            <div className="small muted">Самые важные, приоритет {kindLabel}:</div>
            <ul className="news-map-list small">
              {activeCluster.items.slice(0, CLUSTER_PREVIEW).map((item) => (
                <li key={item.id}>
                  <span className={`priority priority-${scoreOf(item) ? scoreBand(scoreOf(item)) : 'low'}`}>{scoreOf(item) ?? '–'}</span>
                  <Link to={`/event/${item.id}`}>{item.title}</Link>
                </li>
              ))}
            </ul>
            <button type="button" className="btn news-map-open" onClick={() => zoomToRegion(activeCluster.code)}>
              Приблизить регион
            </button>
          </div>
        )}
      </div>

      <div className="news-map-legend small muted">
        <span><i className="dot point-high" /> от 7</span>
        <span><i className="dot point-medium" /> 4–6</span>
        <span><i className="dot point-low" /> 1–3</span>
        <span><i className="dot ring" /> влияет и на другие регионы</span>
        <span><i className="dot cluster" /> группа статей региона</span>
        <span><i className="dot mine" /> ваш регион</span>
      </div>
      <p className="small muted news-map-note">
        {data.loading ? 'Загружаем статьи...' : (
          <>
            Число в кружке – приоритет {kindLabel}. Статья стоит в регионе, где произошло событие; наведите на точку
            с фиолетовым кольцом, и стрелки покажут, на какие регионы она влияет. Группу нажмите, чтобы приблизить.
            {' '}На карте {data.items.length < data.withRegions
              ? `${data.items.length} самых важных статей из ${data.withRegions} с регионами`
              : `статей с регионами: ${data.withRegions}`}.
            {data.withoutRegion > 0 && ` Еще ${data.withoutRegion} без региона: новости всей страны и о загранице.`}
          </>
        )}
      </p>
    </div>
  );
}

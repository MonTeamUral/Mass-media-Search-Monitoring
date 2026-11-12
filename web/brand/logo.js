// Знак системы: темно-синяя плитка, герб России без щита и волны сигнала в обе стороны от голов орла:
// одна голова следит за СМИ, другая – за запросами жителей. Все в системе координат 512x512
const EAGLE_RATIO = 9396.5 / 10325.4;

function arcPath(cx, cy, r, fromDeg, toDeg) {
  const rad = (d) => (d * Math.PI) / 180;
  const x1 = cx + r * Math.cos(rad(fromDeg)), y1 = cy + r * Math.sin(rad(fromDeg));
  const x2 = cx + r * Math.cos(rad(toDeg)), y2 = cy + r * Math.sin(rad(toDeg));
  return `M${x1.toFixed(1)} ${y1.toFixed(1)} A${r} ${r} 0 0 1 ${x2.toFixed(1)} ${y2.toFixed(1)}`;
}

// opts: tile (цвет или null), radius (скругление), eagleH, eagleY, waves [{r, w, color, opacity}], span (полуугол дуги),
// tilt (наклон дуг вверх, к головам), ring (кольцо вокруг)
function mark(o) {
  const eh = o.eagleH, ew = eh * EAGLE_RATIO, cx = 256, cy = o.eagleY ?? 256;
  const parts = [];
  if (o.tile) parts.push(`<rect width="512" height="512" rx="${o.radius ?? 112}" fill="${o.tile}"/>`);
  if (o.circle) parts.push(`<circle cx="256" cy="256" r="256" fill="${o.circle}"/>`);
  if (o.ring) parts.push(`<circle cx="256" cy="256" r="${o.ring.r}" fill="none" stroke="${o.ring.color}" stroke-width="${o.ring.w}"/>`);
  const wcy = o.wavesY ?? cy;
  for (const wave of o.waves || []) {
    const tilt = o.tilt || 0, span = o.span || 38;
    // справа: дуга вокруг 0° (с наклоном вверх -tilt), слева – вокруг 180° (+tilt)
    parts.push(`<path d="${arcPath(256, wcy, wave.r, -tilt - span, -tilt + span)}" fill="none" stroke="${wave.color}" stroke-opacity="${wave.opacity ?? 1}" stroke-width="${wave.w}" stroke-linecap="round"/>`);
    parts.push(`<path d="${arcPath(256, wcy, wave.r, 180 + tilt - span, 180 + tilt + span)}" fill="none" stroke="${wave.color}" stroke-opacity="${wave.opacity ?? 1}" stroke-width="${wave.w}" stroke-linecap="round"/>`);
  }
  const eagle = `<image href="gerb-rf.svg" x="${(cx - ew / 2).toFixed(1)}" y="${(cy - eh / 2).toFixed(1)}" width="${ew.toFixed(1)}" height="${eh.toFixed(1)}"/>`;
  return { back: parts.join(''), eagle, box: [cx - ew / 2, cy - eh / 2, ew, eh] };
}

// PNG знака: фон и волны рисуются из SVG, орел – из файла герба поверх, без искажений
const FINAL = { tile: '#12357a', eagleH: 330, eagleY: 262, waves: [{ r: 196, w: 18, color: '#8dbbff' }, { r: 234, w: 18, color: '#8dbbff', opacity: 0.5 }], span: 26, tilt: 14, wavesY: 250 };

const loadImage = (src) => new Promise((resolve, reject) => { const img = new Image(); img.onload = () => resolve(img); img.onerror = reject; img.src = src; });

// fullBleed – квадрат без скругления (маскируемая иконка, iOS); scale – доля размера под знак (поля для маски)
async function render(size, { fullBleed = false, scale = 1 } = {}) {
  const o = { ...FINAL, radius: fullBleed ? 0 : 112 };
  const m = mark(o);
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = size;
  const ctx = canvas.getContext('2d');
  ctx.imageSmoothingQuality = 'high';
  const k = size / 512;
  // фон всегда на весь размер, волны и орел – в масштабе scale вокруг центра
  const tile = `<rect width="512" height="512" rx="${o.radius}" fill="${o.tile}"/>`;
  const waves = m.back.replace(/<rect[^>]*\/>/, '');
  const backSvg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="${size}" height="${size}">${tile}<g transform="translate(${256 * (1 - scale)} ${256 * (1 - scale)}) scale(${scale})">${waves}</g></svg>`;
  const back = await loadImage(URL.createObjectURL(new Blob([backSvg], { type: 'image/svg+xml' })));
  ctx.drawImage(back, 0, 0, size, size);
  const [x, y, w, h] = m.box;
  const eagle = await loadImage('gerb-rf.svg');
  const tx = (v) => (256 + (v - 256) * scale) * k;
  ctx.drawImage(eagle, tx(x), tx(y), w * scale * k, h * scale * k);
  return new Promise((resolve) => canvas.toBlob(resolve, 'image/png'));
}


// файлы, которые лежат в кабинете: путь от папки web, размер и как рисовать
const FILES = [
  ['src/assets/logo-mark.png', 256, {}],
  ['public/icons/icon-192.png', 192, {}],
  ['public/icons/icon-512.png', 512, {}],
  ['public/icons/icon-maskable-512.png', 512, { fullBleed: true, scale: 0.78 }],
  ['public/icons/apple-touch-icon.png', 180, { fullBleed: true, scale: 0.9 }],
];

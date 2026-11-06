import { useEffect, useMemo, useRef } from 'react';
import DOMPurify from 'dompurify';

// Тело статьи с разметкой (news.content_html): абзацы, заголовки, списки, ссылки, цитаты, таблицы,
// картинки и видео. Collector уже очистил его, здесь разметка чистится еще раз перед вставкой в страницу.
// Картинки и видео грузятся с сайтов источников: картинки без Referer, видео только с этих сервисов
// (тот же список, что в collector/.../ArticleHtml.java)
const VIDEO_HOSTS = ['youtube.com', 'youtube-nocookie.com', 'rutube.ru', 'vk.com', 'vkvideo.ru', 'ok.ru', 'dzen.ru', 'player.vimeo.com'];
// Плеер VK на странице с адресом из локальной сети (http://192.168.…) пишет «Видео недоступно», без Referer
// показывает видео. YouTube, наоборот, без Referer не играет, поэтому правило только для VK
const NO_REFERRER_VIDEO_HOSTS = ['vk.com', 'vkvideo.ru'];

const hostOf = (src) => new URL(src).hostname.replace(/^www\./, '');

function isVideo(src) {
  try {
    return new URL(src).protocol === 'https:' && VIDEO_HOSTS.includes(hostOf(src));
  } catch {
    return false;
  }
}

DOMPurify.addHook('afterSanitizeAttributes', (node) => {
  if (node.tagName === 'A') {
    node.setAttribute('target', '_blank');
    node.setAttribute('rel', 'noopener noreferrer');
  } else if (node.tagName === 'IMG') {
    node.setAttribute('loading', 'lazy');
    node.setAttribute('referrerpolicy', 'no-referrer');
  } else if (node.tagName === 'IFRAME') {
    node.setAttribute('loading', 'lazy');
    node.setAttribute('allow', 'autoplay; encrypted-media; fullscreen; picture-in-picture');
    node.setAttribute('allowfullscreen', '');
    try {
      if (NO_REFERRER_VIDEO_HOSTS.includes(hostOf(node.getAttribute('src') || ''))) {
        node.setAttribute('referrerpolicy', 'no-referrer');
      }
    } catch {
      // адрес без хоста: такой iframe все равно уберется в cleanHtml
    }
  }
});

const CONFIG = {
  ADD_TAGS: ['iframe'],
  ADD_ATTR: ['allow', 'allowfullscreen', 'target', 'loading', 'referrerpolicy'],
  FORBID_ATTR: ['style', 'class', 'id'],
  RETURN_DOM_FRAGMENT: true,
};

function cleanHtml(html) {
  const fragment = DOMPurify.sanitize(html, CONFIG);
  fragment.querySelectorAll('iframe').forEach((frame) => {
    if (!isVideo(frame.getAttribute('src') || '')) frame.remove();
  });
  const box = document.createElement('div');
  box.append(fragment);
  return box.innerHTML;
}

// есть ли в теле статьи картинка: тогда отдельную картинку над текстом не показываем, она там же
export const hasImages = (html) => /<img\s/i.test(html || '');

export default function ArticleBody({ html }) {
  const ref = useRef(null);
  const clean = useMemo(() => cleanHtml(html), [html]);

  // Картинку, которую сайт не отдал, убираем вместе с подписью, чтобы не висел значок битой картинки.
  // Некоторые сайты (N1) вместо ошибки отдают пиксель 1×1 – его тоже
  useEffect(() => {
    const images = [...ref.current.querySelectorAll('img')];
    const drop = (image) => (image.closest('figure') || image).remove();
    const check = (event) => {
      if (event.type === 'error' || event.target.naturalWidth <= 1) drop(event.target);
    };
    images.forEach((image) => {
      // картинка могла загрузиться раньше, чем добавились обработчики
      if (image.complete) {
        if (image.naturalWidth <= 1) drop(image);
        return;
      }
      image.addEventListener('load', check);
      image.addEventListener('error', check);
    });
    return () => images.forEach((image) => {
      image.removeEventListener('load', check);
      image.removeEventListener('error', check);
    });
  }, [clean]);

  return <div className="article-body" ref={ref} dangerouslySetInnerHTML={{ __html: clean }} />;
}

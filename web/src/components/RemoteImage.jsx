import { useState } from 'react';

// Картинка статьи с сайта источника (#39): к нам она не скачивается, браузер грузит ее по ссылке.
// Запрос идет без Referer: часть сайтов не отдает картинки чужим страницам. Если картинки нет
// или сайт ее не отдал, вместо нее показывается fallback (по умолчанию ничего).
export default function RemoteImage({ src, className, fallback = null }) {
  // адрес, который не загрузился: при смене статьи новая картинка пробуется заново
  const [failed, setFailed] = useState(null);
  if (!src || failed === src) return fallback;
  return (
    <img
      className={className}
      src={src}
      alt=""
      loading="lazy"
      decoding="async"
      referrerPolicy="no-referrer"
      onError={() => setFailed(src)}
    />
  );
}

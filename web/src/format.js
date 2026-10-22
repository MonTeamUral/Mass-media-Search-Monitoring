// Даты и числа по правилам оформления: «26 сентября 2026, 10:12», «1 248»

export function formatDateTime(iso) {
  if (!iso) return null;
  const date = new Date(iso);
  const day = date.toLocaleDateString('ru-RU', { day: 'numeric', month: 'long', year: 'numeric' }).replace(/\s*г\.$/, '');
  const time = date.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' });
  return `${day}, ${time}`;
}

export const formatNumber = (value) => value.toLocaleString('ru-RU');

// Копирование в буфер обмена; false, если браузер не дал доступ
export async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

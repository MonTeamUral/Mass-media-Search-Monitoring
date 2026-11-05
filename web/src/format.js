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
// navigator.clipboard браузер дает только на HTTPS и localhost, а кабинет на сервере пока открывается по HTTP.
// Там копируем по-старому: через скрытое поле и команду копирования. Она должна сработать сразу по нажатию
// кнопки, поэтому до нее в этой ветке нет ни одного await.
export async function copyText(text) {
  if (window.isSecureContext && navigator.clipboard) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      return copyWithField(text);
    }
  }
  return copyWithField(text);
}

function copyWithField(text) {
  const active = document.activeElement;
  const field = document.createElement('textarea');
  field.value = text;
  field.setAttribute('readonly', '');
  field.style.position = 'fixed';
  field.style.top = '0';
  field.style.opacity = '0';
  document.body.append(field);
  field.select();
  let copied = false;
  try {
    copied = document.execCommand('copy');
  } catch {
    copied = false;
  }
  field.remove();
  // фокус возвращается на кнопку, с которой копировали
  active?.focus();
  return copied;
}

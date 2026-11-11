// Данные заглушки API. Хранятся в браузере, чтобы регистрация, фокус и ключи переживали перезагрузку страницы.

const KEY = 'msmm.mock-db';

export const INDUSTRIES = [
  { code: 'oil_gas', name: 'Нефть и газ' },
  { code: 'energy', name: 'Энергетика' },
  { code: 'metals', name: 'Металлургия и добыча' },
  { code: 'machinery', name: 'Машиностроение' },
  { code: 'chemicals', name: 'Химия' },
  { code: 'agro', name: 'АПК' },
  { code: 'retail', name: 'Ритейл' },
  { code: 'finance', name: 'Финансы и банки' },
  { code: 'fintech', name: 'Финтех' },
  { code: 'telecom_it', name: 'Телеком и IT' },
  { code: 'transport', name: 'Транспорт и логистика' },
  { code: 'construction', name: 'Строительство и недвижимость' },
  { code: 'macro', name: 'Макроэкономика, бюджет и налоги' },
  { code: 'health', name: 'Здравоохранение' },
  { code: 'education', name: 'Образование и наука' },
  { code: 'social', name: 'Социальная сфера' },
  { code: 'security', name: 'Безопасность, ЧС и правопорядок' },
  { code: 'utilities', name: 'ЖКХ и благоустройство' },
  { code: 'politics', name: 'Политика и госуправление' },
  { code: 'culture', name: 'Культура и спорт' },
  { code: 'ecology', name: 'Экология и природа' },
  { code: 'other', name: 'Прочее' },
];

export const DEMO_USER = { email: 'demo@example.ru', password: 'demo12345' };

const hoursAgo = (hours) => new Date(Date.now() - hours * 3600 * 1000).toISOString();

function seed() {
  return {
    nextId: 3,
    users: [{ id: 1, email: DEMO_USER.email, password: DEMO_USER.password, created_at: hoursAgo(72) }],
    focus: {
      1: { industry_code: 'energy', task_text: 'Анализ рисков Газпрома по поставкам газа в Европу', updated_at: hoursAgo(20) },
    },
    tokens: [
      { id: 2, user_id: 1, name: 'Рабочий ноутбук', token: 'msmm_demo0000000000000000000000000000', created_at: hoursAgo(48), last_used_at: hoursAgo(3), revoked_at: null },
    ],
    // выданные JWT заглушки: токен -> id пользователя
    sessions: {},
  };
}

export function load() {
  try {
    const raw = localStorage.getItem(KEY);
    if (raw) return JSON.parse(raw);
  } catch { /* начнём с чистых данных */ }
  return seed();
}

export function save(db) {
  try { localStorage.setItem(KEY, JSON.stringify(db)); } catch { /* данные заглушки живут до перезагрузки */ }
}

export const STATS = {
  news_total: 1248,
  news_by_status: { new: 12, processing: 1, indexed: 1187, skipped: 41, failed: 7 },
  sources_enabled: 3,
};

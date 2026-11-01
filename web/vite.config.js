import { readdirSync } from 'node:fs';
import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';

// Пути всех файлов папки относительно неё самой
function listFiles(dir, prefix = '') {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) =>
    entry.isDirectory()
      ? listFiles(`${dir}/${entry.name}`, `${prefix}${entry.name}/`)
      : [`${prefix}${entry.name}`]);
}

// Собирает sw.js: при установке кладёт в кэш все файлы сборки,
// чтобы приложение открывалось без сети.
function serviceWorker() {
  return {
    name: 'service-worker',
    apply: 'build',
    generateBundle(_, bundle) {
      const files = ['./', ...Object.keys(bundle), ...listFiles('public')].filter((file) => file !== 'index.html');
      const source = `const CACHE = 'monitoring-${Date.now().toString(36)}';
const FILES = ${JSON.stringify(files)};

self.addEventListener('install', (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(FILES)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((key) => key !== CACHE).map((key) => caches.delete(key))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener('fetch', (event) => {
  const { request } = event;
  if (request.method !== 'GET' || new URL(request.url).origin !== self.location.origin) return;
  // страница: сначала сеть, без сети сохранённая копия; остальные файлы: сначала кэш
  event.respondWith(
    request.mode === 'navigate'
      ? fetch(request).catch(() => caches.match('./'))
      : caches.match(request).then((cached) => cached || fetch(request)),
  );
});
`;
      this.emitFile({ type: 'asset', fileName: 'sw.js', source });
    },
  };
}

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '');
  return {
    plugins: [react(), serviceWorker()],
    // относительные пути, чтобы собранный макет работал из любой папки
    base: './',
    server: {
      port: 5173,
      strictPort: true,
      // когда заглушка API выключена, /api уходит на настоящий backend
      proxy: { '/api': env.VITE_API_PROXY || 'http://localhost:8000' },
    },
  };
});

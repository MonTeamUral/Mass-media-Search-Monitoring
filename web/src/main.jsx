import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { HashRouter } from 'react-router-dom';
import App from './App.jsx';
import { AuthProvider } from './auth.jsx';
import { LiveProvider } from './live.jsx';
import './styles.css';

// Заглушка API кабинета работает только в режиме разработки и выключается в .env.development
async function startApiMock() {
  if (!import.meta.env.DEV || import.meta.env.VITE_API_MOCK === 'false') return;
  const { worker } = await import('./mocks/browser.js');
  await worker.start({
    onUnhandledRequest: 'bypass',
    quiet: true,
    serviceWorker: { url: `${import.meta.env.BASE_URL}mockServiceWorker.js` },
  });
}

startApiMock().then(() => {
  createRoot(document.getElementById('root')).render(
    <StrictMode>
      <HashRouter>
        <AuthProvider>
          <LiveProvider>
            <App />
          </LiveProvider>
        </AuthProvider>
      </HashRouter>
    </StrictMode>,
  );
});

// Service worker есть только в собранной версии (npm run build)
if (import.meta.env.PROD && 'serviceWorker' in navigator) {
  window.addEventListener('load', () => navigator.serviceWorker.register('./sw.js'));
}

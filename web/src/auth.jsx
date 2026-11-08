import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { Navigate, useLocation } from 'react-router-dom';
import { api, setUnauthorizedHandler, tokenStore } from './api/client.js';

// Вход в кабинет: токен хранится в браузере, пользователь загружается по /api/me
const AuthContext = createContext(null);

export const useAuth = () => useContext(AuthContext);

export function AuthProvider({ children }) {
  // undefined: токен есть, пользователь ещё загружается; null: не вошёл
  const [user, setUser] = useState(() => (tokenStore.get() ? undefined : null));

  const logout = useCallback(() => {
    tokenStore.clear();
    setUser(null);
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(logout);
  }, [logout]);

  useEffect(() => {
    if (user !== undefined) return;
    // при 401 выход сделает обработчик; при других ошибках токен сохраняем до следующей попытки
    api('/me').then(setUser).catch(() => setUser(null));
  }, [user]);

  // inviteCode – код приглашения, если регистрация по приглашению (GET /api/auth/registration)
  const enter = useCallback(async (mode, email, password, inviteCode = '') => {
    const data = await api(mode === 'register' ? '/auth/register' : '/auth/login', {
      method: 'POST',
      body: mode === 'register' ? { email, password, invite_code: inviteCode.trim() || null } : { email, password },
    });
    tokenStore.set(data.access_token);
    setUser(data.user);
  }, []);

  const value = useMemo(() => ({ user, enter, logout }), [user, enter, logout]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

// Страницы кабинета: без входа отправляем на страницу входа и возвращаем обратно после него
export function RequireAuth({ children }) {
  const { user } = useAuth();
  const location = useLocation();
  if (user === undefined) return <p className="muted">Загружаем кабинет…</p>;
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  return children;
}

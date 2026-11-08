import { useEffect, useState } from 'react';
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom';
import { useAuth } from '../auth.jsx';
import { api } from '../api/client.js';
import { DEMO_USER } from '../mocks/db.js';

const MOCK = import.meta.env.DEV && import.meta.env.VITE_API_MOCK !== 'false';

const TEXT = {
  login: {
    title: 'Вход в кабинет',
    lead: 'В кабинете вы указываете, чем сейчас заняты, и подключаете своего ИИ-ассистента.',
    submit: 'Войти',
    busy: 'Входим…',
    other: { to: '/register', text: 'Нет учётной записи? Зарегистрироваться' },
  },
  register: {
    title: 'Регистрация',
    lead: 'Учётная запись нужна, чтобы система знала вашу отрасль и задачу и подбирала новости под них.',
    submit: 'Зарегистрироваться',
    busy: 'Регистрируем…',
    other: { to: '/login', text: 'Уже есть учётная запись? Войти' },
  },
};

export default function Login({ mode }) {
  const { user, enter } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [inviteCode, setInviteCode] = useState('');
  // регистрация по приглашению: тогда нужно поле для кода
  const [inviteRequired, setInviteRequired] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const text = TEXT[mode];
  const back = location.state?.from || '/cabinet';

  useEffect(() => {
    if (mode !== 'register') return;
    api('/auth/registration').then((info) => setInviteRequired(info.invite_required)).catch(() => {});
  }, [mode]);

  if (user) return <Navigate to={back} replace />;

  async function submit(event) {
    event.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await enter(mode, email, password, inviteCode);
      navigate(back, { replace: true });
    } catch (failure) {
      setError(failure);
      setBusy(false);
    }
  }

  return (
    <div className="auth">
      <div className="page-head">
        <div>
          <h1>{text.title}</h1>
          <p>{text.lead}</p>
        </div>
      </div>

      <form className="card form" onSubmit={submit} noValidate>
        {error && <div className="form-error" role="alert">{error.message}</div>}

        <div className="field">
          <label htmlFor="email">Рабочая почта</label>
          <input
            id="email"
            type="email"
            autoComplete="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            aria-invalid={error?.field === 'email' || undefined}
            required
          />
        </div>

        <div className="field">
          <label htmlFor="password">Пароль</label>
          <input
            id="password"
            type="password"
            autoComplete={mode === 'register' ? 'new-password' : 'current-password'}
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            aria-invalid={error?.field === 'password' || undefined}
            aria-describedby={mode === 'register' ? 'password-hint' : undefined}
            required
          />
          {mode === 'register' && <span className="field-hint" id="password-hint">Не короче 8 символов.</span>}
        </div>

        {mode === 'register' && inviteRequired && (
          <div className="field">
            <label htmlFor="invite">Код приглашения</label>
            <input
              id="invite"
              type="text"
              autoComplete="off"
              value={inviteCode}
              onChange={(event) => setInviteCode(event.target.value)}
              aria-invalid={error?.field === 'invite_code' || undefined}
              aria-describedby="invite-hint"
              required
            />
            <span className="field-hint" id="invite-hint">Регистрация по приглашению: код выдает администратор системы.</span>
          </div>
        )}

        <div className="form-actions">
          <button className="btn btn-primary" type="submit" disabled={busy}>{busy ? text.busy : text.submit}</button>
          <Link to={text.other.to} state={location.state}>{text.other.text}</Link>
        </div>
      </form>

      {MOCK && (
        <p className="small muted chat-note">
          Демо-режим: данные хранятся только в этом браузере. Можно зарегистрироваться с любой почтой или войти
          как {DEMO_USER.email}, пароль {DEMO_USER.password}.
        </p>
      )}
    </div>
  );
}

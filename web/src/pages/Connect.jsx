import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useApp } from '../AppContext.jsx';
import { api } from '../api/client.js';
import { copyText, formatDateTime } from '../format.js';
import Icon from '../components/Icon.jsx';

// На сервере кабинет и MCP открываются с одного адреса; в разработке адрес задаётся в .env.development
const MCP_URL = import.meta.env.VITE_MCP_URL || `${window.location.origin}/mcp`;
const SERVER_NAME = 'monitoring-smi';
// Заглушка латиницей: русские буквы в заголовке HTTP Cursor не отправляет и падает с непонятной ошибкой
// («Cannot convert argument to a ByteString»), а с этой заглушкой сервер честно ответит, что нужен ключ
const KEY_PLACEHOLDER = 'msmm_xxxxxxxx';

function cursorConfig(key) {
  return JSON.stringify({
    mcpServers: { [SERVER_NAME]: { url: MCP_URL, headers: { Authorization: `Bearer ${key}` } } },
  }, null, 2);
}

// Codex (приложение, расширение в IDE и терминал) читает серверы из ~/.codex/config.toml. Ключ он берет
// из переменной окружения, имя которой указано в bearer_token_env_var: так ключ не лежит в файле настроек
const CODEX_KEY_VAR = 'MSMM_MCP_KEY';

function codexKeyCommand(key) {
  return `setx ${CODEX_KEY_VAR} "${key}"`;
}

function codexConfig() {
  return `[mcp_servers.${SERVER_NAME}]\nurl = "${MCP_URL}"\nbearer_token_env_var = "${CODEX_KEY_VAR}"`;
}

function codexCommand() {
  return `codex mcp add ${SERVER_NAME} --url ${MCP_URL} --bearer-token-env-var ${CODEX_KEY_VAR}`;
}

// Claude Desktop подключает удалённые серверы через mcp-remote; заголовок передаётся переменной без пробелов в аргументах
function claudeConfig(key) {
  const args = ['-y', 'mcp-remote', MCP_URL, '--header', 'Authorization:${AUTH_HEADER}'];
  if (MCP_URL.startsWith('http://')) args.splice(3, 0, '--allow-http');
  return JSON.stringify({
    mcpServers: { [SERVER_NAME]: { command: 'npx', args, env: { AUTH_HEADER: `Bearer ${key}` } } },
  }, null, 2);
}

export default function Connect() {
  const { notify } = useApp();
  const [tokens, setTokens] = useState(null);
  const [loadError, setLoadError] = useState(null);
  // только что созданный ключ: показывается один раз, пока открыта страница
  const [created, setCreated] = useState(null);
  const key = created?.token ?? KEY_PLACEHOLDER;

  useEffect(() => {
    api('/tokens').then(setTokens).catch(setLoadError);
  }, []);

  async function copy(text, done) {
    const reminder = text.includes(KEY_PLACEHOLDER) ? ` Замените в них ${KEY_PLACEHOLDER} на свой ключ.` : '';
    if (await copyText(text)) notify(done + reminder);
    else notify('Не получилось скопировать автоматически. Выделите текст и скопируйте вручную.');
  }

  return (
    <>
      <Link className="back-link" to="/cabinet">
        <Icon name="arrowLeft" />
        Назад в кабинет
      </Link>
      <div className="page-head">
        <div>
          <h1>Подключение ассистента</h1>
          <p>
            Ассистент подключается к системе по личному ключу доступа. Создайте ключ, вставьте его в настройки
            ассистента, и он начнёт находить новости по вашему фокусу.
          </p>
        </div>
      </div>

      <CreateKeyCard
        created={created}
        onCreated={(token) => {
          setCreated(token);
          setTokens((list) => [token, ...(list ?? [])]);
        }}
        onCopy={() => copy(created.token, 'Ключ скопирован.')}
      />

      <KeysCard
        tokens={tokens}
        error={loadError}
        onRevoked={(id) => {
          setTokens((list) => list.filter((token) => token.id !== id));
          if (created?.id === id) setCreated(null);
          notify('Ключ отозван. Ассистент с этим ключом больше не подключится.');
        }}
      />

      <section className="card" aria-labelledby="howto-title">
        <h2 id="howto-title">Как подключить</h2>
        <dl className="kv">
          <dt>Адрес сервера</dt>
          <dd><code>{MCP_URL}</code></dd>
          <dt>Протокол</dt>
          <dd>Streamable HTTP</dd>
          <dt>Заголовок</dt>
          <dd><code>Authorization: Bearer {key}</code></dd>
        </dl>
        <p className="small muted howto-note">
          {created
            ? 'В примеры ниже уже подставлен ваш новый ключ.'
            : `Вместо ${KEY_PLACEHOLDER} вставьте свой ключ: он показывается один раз при создании. Проще всего `
              + 'создать новый ключ выше: он сам подставится в настройки ниже.'}
        </p>

        <h3 className="howto-title">Cursor</h3>
        <p className="small">
          Добавьте в файл <code>.cursor/mcp.json</code> в папке пользователя (на Windows:
          {' '}<code>%USERPROFILE%\.cursor\mcp.json</code>) и перезапустите Cursor.
        </p>
        <Snippet text={cursorConfig(key)} onCopy={(text) => copy(text, 'Настройки для Cursor скопированы.')} />

        <h3 className="howto-title">Codex</h3>
        <p className="small">
          Шаг 1. Сохраните ключ в переменной окружения: выполните команду в PowerShell или командной строке
          Windows. На macOS и Linux вместо нее добавьте в файл <code>~/.zshrc</code> или <code>~/.bashrc</code> строку
          {' '}<code>export {CODEX_KEY_VAR}="ключ"</code>.
        </p>
        <Snippet text={codexKeyCommand(key)} onCopy={(text) => copy(text, 'Команда для ключа скопирована.')} />
        <p className="small">
          Шаг 2. Добавьте сервер в файл <code>.codex/config.toml</code> в папке пользователя (на Windows:
          {' '}<code>%USERPROFILE%\.codex\config.toml</code>). Настройки общие для приложения Codex, расширения в редакторе
          и Codex в терминале. После этого полностью закройте и снова откройте Codex, чтобы он увидел ключ.
        </p>
        <Snippet text={codexConfig()} onCopy={(text) => copy(text, 'Настройки для Codex скопированы.')} />
        <p className="small">Если пользуетесь Codex в терминале, вместо правки файла можно выполнить команду:</p>
        <Snippet text={codexCommand()} onCopy={(text) => copy(text, 'Команда для Codex скопирована.')} />

        <h3 className="howto-title">Claude Desktop</h3>
        <p className="small">
          В Claude Desktop откройте «Настройки → Разработчик → Изменить конфигурацию», вставьте в файл и
          перезапустите программу. Нужен установленный Node.js: подключение идёт через программу mcp-remote.
        </p>
        <Snippet text={claudeConfig(key)} onCopy={(text) => copy(text, 'Настройки для Claude Desktop скопированы.')} />

        <h3 className="howto-title">Другие ассистенты</h3>
        <p className="small">
          Подойдёт любая программа с поддержкой MCP по Streamable HTTP: укажите адрес сервера и заголовок из начала
          этого блока. Чтобы проверить подключение, спросите ассистента: «Какие новости по моей отрасли за неделю?»
        </p>
      </section>
    </>
  );
}

function CreateKeyCard({ created, onCreated, onCopy }) {
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  async function create(event) {
    event.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const token = await api('/tokens', { method: 'POST', body: { name: name.trim() } });
      onCreated(token);
      setName('');
    } catch (failure) {
      setError(failure);
    }
    setBusy(false);
  }

  return (
    <section className="card" aria-labelledby="create-title">
      <h2 id="create-title">Новый ключ доступа</h2>
      <form className="form" onSubmit={create}>
        {error && <div className="form-error" role="alert">{error.message}</div>}
        <div className="field">
          <label htmlFor="key-name">Название ключа</label>
          <input
            id="key-name"
            type="text"
            maxLength={100}
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="Например: рабочий ноутбук"
            aria-describedby="key-name-hint"
          />
          <span className="field-hint" id="key-name-hint">По названию вы потом узнаете ключ в списке, если его понадобится отозвать.</span>
        </div>
        <div className="form-actions">
          <button className="btn btn-primary" type="submit" disabled={busy}>
            <Icon name="key" />
            {busy ? 'Создаём…' : 'Создать ключ'}
          </button>
        </div>
      </form>

      {created && (
        <div className="token-new" role="status">
          <p>
            <strong>Ключ «{created.name}» создан.</strong> Скопируйте его сейчас: после ухода со страницы показать его
            ещё раз не получится. Если ключ потеряется, отзовите его и создайте новый.
          </p>
          <pre className="code code-token">{created.token}</pre>
          <div className="btn-row">
            <button className="btn" type="button" onClick={onCopy}>
              <Icon name="copy" />
              Скопировать ключ
            </button>
          </div>
        </div>
      )}
    </section>
  );
}

function KeysCard({ tokens, error, onRevoked }) {
  // ключ, для которого показан вопрос «Отозвать?»
  const [confirmId, setConfirmId] = useState(null);
  const [busyId, setBusyId] = useState(null);
  const [revokeError, setRevokeError] = useState(null);

  async function revoke(id) {
    setRevokeError(null);
    setBusyId(id);
    try {
      await api(`/tokens/${id}`, { method: 'DELETE' });
      setConfirmId(null);
      onRevoked(id);
    } catch (failure) {
      setRevokeError(failure);
    }
    setBusyId(null);
  }

  return (
    <section className="card" aria-labelledby="keys-title">
      <h2 id="keys-title">Ваши ключи</h2>
      {error && <div className="form-error" role="alert">{error.message}</div>}
      {revokeError && <div className="form-error" role="alert">{revokeError.message}</div>}
      {!tokens && !error && <p className="muted">Загружаем…</p>}
      {tokens?.length === 0 && (
        <p className="empty">Ключей пока нет. Создайте первый ключ выше, чтобы подключить ассистента.</p>
      )}
      {tokens?.length > 0 && (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr><th>Название</th><th>Создан</th><th>Последнее подключение</th><th><span className="visually-hidden">Действия</span></th></tr>
            </thead>
            <tbody>
              {tokens.map((token) => (
                <tr key={token.id}>
                  <td>
                    <div className="cell-main">
                      <div className="icon-box small"><Icon name="key" /></div>
                      {token.name}
                    </div>
                  </td>
                  <td data-label="Создан">{formatDateTime(token.created_at)}</td>
                  <td data-label="Последнее подключение">{formatDateTime(token.last_used_at) ?? 'Ещё не подключался'}</td>
                  <td className="cell-actions">
                    {confirmId === token.id ? (
                      <div className="confirm">
                        <span>Отозвать ключ? Ассистент с ним перестанет подключаться.</span>
                        <div className="confirm-buttons">
                          <button className="btn btn-danger" type="button" disabled={busyId === token.id} onClick={() => revoke(token.id)}>
                            {busyId === token.id ? 'Отзываем…' : 'Отозвать'}
                          </button>
                          <button className="btn" type="button" onClick={() => setConfirmId(null)}>Отмена</button>
                        </div>
                      </div>
                    ) : (
                      <button className="btn" type="button" onClick={() => setConfirmId(token.id)}>Отозвать</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function Snippet({ text, onCopy }) {
  return (
    <div className="snippet">
      <pre className="code">{text}</pre>
      <button className="btn" type="button" onClick={() => onCopy(text)}>
        <Icon name="copy" />
        Скопировать
      </button>
    </div>
  );
}

# Домашний сервер

Кабинет, бот и сбор новостей работают на домашнем компьютере с Windows и Docker Desktop, а коллеги открывают кабинет из интернета по HTTPS. Сертификат Let's Encrypt Caddy получает и продлевает сам.

Docker Desktop уже работает внутри WSL2, отдельную виртуалку ставить не нужно. Сервер – отдельная копия проекта из `main` в своей папке и под своим именем в compose (`msmm-server`), поэтому стенд для разработки ему не мешает. Запускать оба сразу без нужды не стоит: каждому нужно около 6 ГБ памяти.

## 1. Что проверить до начала

**Белый IP-адрес.** Откройте страницу роутера и найдите адрес WAN (внешний, интернет). Сравните его с адресом, который видят снаружи:

```powershell
curl.exe -s https://ifconfig.me
```

- Адреса совпадают – IP «белый», можно продолжать.
- В роутере адрес вида `10.x.x.x`, `100.64–100.127.x.x`, `172.16–31.x.x` или `192.168.x.x` – это общий адрес провайдера (CGNAT). Проброс портов не сработает, у провайдера нужно заказать белый IP (обычно платная услуга).

**Адрес сайта** – одно из двух:

- **домен** (надежнее): бесплатный `msmm.duckdns.org` на [duckdns.org](https://www.duckdns.org) или свой. Домашний IP обычно меняется, а домен с автообновлением адреса продолжит работать. `ACME_PROFILE=classic`;
- **сам IP-адрес**: Let's Encrypt выдает на IP только короткие сертификаты (около 6 дней), Caddy продлевает их сам. `ACME_PROFILE=shortlived`. Если IP сменится, нужно поменять `SITE_ADDRESS` и перезапустить proxy.

**Компьютер.**

- Не засыпать: Параметры → Система → Питание → «Переводить в спящий режим» – «Никогда».
- Docker Desktop → Settings → General → «Start Docker Desktop when you sign in». Docker Desktop стартует, когда пользователь вошел в Windows: после перезагрузки (например, после отключения света) нужно войти.
- Порты 80 и 443 на компьютере свободны:

  ```powershell
  netstat -ano | findstr ":80 :443" | findstr LISTENING
  ```

  Если что-то нашлось, это другой веб-сервер (например, IIS) – его нужно остановить.

## 2. Отдельная копия проекта

В Git Bash:

```bash
git clone https://github.com/MonTeamUral/Mass-media-Search-Monitoring.git /c/msmm-server
cd /c/msmm-server
./infra/gen-env.sh
```

`gen-env.sh` создаст `.env` со случайными паролями. Допишите в `.env`:

```
COMPOSE_PATH_SEPARATOR=:
COMPOSE_FILE=docker-compose.yml:docker-compose.prod.yml:docker-compose.home.yml
COMPOSE_PROJECT_NAME=msmm-server

SITE_ADDRESS=msmm.duckdns.org
ACME_PROFILE=classic

REGISTRATION_CODE=придумайте-код-для-коллег
```

- `SITE_ADDRESS` – домен или IP из шага 1, для IP – `ACME_PROFILE=shortlived`.
- `REGISTRATION_CODE` обязателен: без него зарегистрироваться сможет любой из интернета. Код выдавайте коллегам сами.
- Модель: `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` (шлюз GigaChat) и `LLM_PROVIDER=openai`, или `GIGACHAT_CREDENTIALS`. Без них новости собираются и ищутся, но без выжимок, приоритета и ассистента.
- Бот: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_BOT_USERNAME` и `CABINET_URL=https://<SITE_ADDRESS>`.

## 3. Запуск

```bash
docker compose up -d
```

При первом запуске embedder скачивает модель (около 2,3 ГБ). Дождитесь, пока у embedder в `docker compose ps` будет `healthy`, затем один раз:

```bash
./infra/garage/init.sh
```

```bash
docker compose --profile app up -d --build
```

Первая сборка – 10–20 минут.

## 4. Брандмауэр Windows

PowerShell от имени администратора:

```powershell
New-NetFirewallRule -DisplayName "MSMM HTTP и HTTPS" -Direction Inbound -Protocol TCP -LocalPort 80,443 -Action Allow
```

## 5. Роутер

- Узнайте адрес компьютера в домашней сети: `ipconfig` → «IPv4-адрес», например `192.168.1.50`.
- В роутере закрепите этот адрес за компьютером (DHCP → резервирование адреса), иначе после перезагрузки он может смениться.
- Проброс портов (Port forwarding, «Виртуальные серверы»): внешний TCP 80 → `192.168.1.50:80` и внешний TCP 443 → `192.168.1.50:443`.
- Пробрасывайте только 80 и 443. Не включайте DMZ и не пробрасывайте другие порты: на компьютере открыты служебные порты Windows (например, 3389 – удаленный рабочий стол), из интернета их видно быть не должно.

## 6. Проверка

```bash
./infra/check.sh
```

Скрипт проверяет контейнеры, базу, очереди, хранилище, эмбеддинги, бэкап, что наружу открыты только разрешенные порты и что Caddy получил сертификат. Если сертификата нет:

```bash
docker compose logs --tail 50 proxy
```

Обычные причины: порты 80 и 443 не проброшены на роутере или закрыты брандмауэром, IP не белый, домен смотрит не на ваш IP.

Затем откройте `https://<SITE_ADDRESS>` **с телефона через мобильный интернет** (не через домашний Wi-Fi): многие роутеры не пускают по внешнему адресу изнутри своей сети. Должен открыться кабинет с замком в адресной строке.

## Обновление

```bash
cd /c/msmm-server
git pull
docker compose --profile app up -d --build
docker compose restart pg-backup
./infra/check.sh
```

## Если сменился IP

- С доменом DuckDNS: обновите адрес на duckdns.org (или поставьте их программу обновления), Caddy ничего менять не нужно.
- С IP-адресом: впишите новый `SITE_ADDRESS` в `.env` и выполните `docker compose up -d proxy`. Новые ссылки – с новым адресом.

## Остановить

```bash
docker compose --profile app stop
```

Данные (база, сертификаты, бэкапы) сохраняются. Не удаляйте том `caddy-data`: без него Caddy будет получать сертификаты заново, а Let's Encrypt дает не больше 5 одинаковых сертификатов в неделю.

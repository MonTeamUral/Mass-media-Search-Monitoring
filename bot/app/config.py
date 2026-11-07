from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # токен от @BotFather. Пусто – бот не запускается и ждет, пока токен впишут в .env
    telegram_bot_token: str = ""
    # прокси до api.telegram.org, если сервер не достает до Telegram напрямую: http://... или socks5://...
    telegram_proxy: str = ""

    # REST API системы: бот берет все данные только через него, как любой внешний клиент
    api_url: str = "http://backend:8000/api"
    # сводку модель составляет до 3 минут (DIGEST_TIMEOUT у backend)
    api_timeout: float = 200.0
    # своя таблица бота: чаты, настройки и отправленные новости (миграция 20261108000002)
    database_url: str

    # адрес кабинета для ссылок «Открыть в кабинете»; пусто – ссылки только на первоисточники
    cabinet_url: str = ""
    # регион для тех, кто не подключил бота к кабинету, как у backend (DEFAULT_REGION)
    default_region: str = "66"
    # часовой пояс бота: по нему «сегодня», время утренней сводки и тихие часы
    bot_timezone: str = "Asia/Yekaterinburg"

    # важные новости: как часто проверять, от какого балла «для меня» и сколько присылать за раз
    alerts_interval_sec: int = 300
    alerts_min_score: int = 7
    alerts_per_check: int = 5
    # важные новости приходят только днем, с alerts_from_hour до alerts_to_hour; ночные – утром
    alerts_from_hour: int = 8
    alerts_to_hour: int = 21
    # отправленные новости помнятся столько дней
    sent_keep_days: int = 14

    # разговор с ассистентом: сколько последних сообщений помнить и через сколько минут тишины забыть
    chat_history: int = 6
    chat_forget_min: int = 30

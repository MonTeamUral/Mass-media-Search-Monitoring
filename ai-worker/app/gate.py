"""Общий ограничитель обращений к модели на весь воркер: разметка статей, сверка выжимок и поисковые запросы.

Зачем: шлюз GigaChat банит по IP за частые запросы. Раньше воркер слал их без пауз, а после отказов
(429, 403) сразу брался за следующую статью и продолжал нагружать шлюз.

Что делает:
- темп: не чаще llm_rpm запросов в минуту, запросы идут ровно, по одному;
- 429 «слишком много запросов»: пауза всех обращений на время из ответа, но не меньше llm_pause_rate_sec;
- отказ доступа (403) llm_denied_to_pause раз подряд: пауза на llm_pause_denied_sec;
- сбои подряд (5xx, таймауты, обрыв связи) llm_failures_to_pause раз: пауза на llm_pause_rate_sec –
  шлюз недоступен, незачем долбить его каждой статьей;
- дневной лимит llm_daily_limit запросов (сутки по UTC); 0 – без лимита;
- шлюз исчерпал бюджет расходов (budget_exceeded): пауза llm_pause_budget_sec, статьи ждут в очереди
  (app/processor.py), а не бракуются. После паузы – одна проба: бюджет мог уже обновиться.
Во время паузы acquire сразу отвечает ModelPaused: статьи сохраняются с вектором, без выжимки, а догонялка
разметит их, когда пауза закончится.
"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import date, datetime, timezone

from app.errors import ModelPaused

logger = logging.getLogger(__name__)

DENIED_STATUSES = {403}


def utc_today() -> date:
    return datetime.now(timezone.utc).date()


class ModelGate:
    def __init__(
        self,
        rpm: int,
        daily_limit: int = 0,
        pause_rate_sec: float = 300,
        pause_denied_sec: float = 1800,
        denied_to_pause: int = 2,
        failures_to_pause: int = 5,
        pause_budget_sec: float = 1800,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        today: Callable[[], date] = utc_today,
    ) -> None:
        self._interval = 60.0 / rpm if rpm > 0 else 0.0
        self._daily_limit = daily_limit
        self._pause_rate = pause_rate_sec
        self._pause_denied = pause_denied_sec
        self._denied_to_pause = denied_to_pause
        self._failures_to_pause = failures_to_pause
        self._pause_budget = pause_budget_sec
        # до какого момента пауза из-за бюджета: тогда статьи не обрабатываются вовсе
        self._budget_until = 0.0
        self._clock = clock
        self._sleep = sleep
        self._today = today
        self._lock = asyncio.Lock()
        self._next = 0.0
        self._paused_until = 0.0
        self._pause_reason = ""
        self._day = today()
        self.used_today = 0
        self._denied = 0
        self._failures = 0

    def _roll_day(self) -> None:
        if self._today() != self._day:
            self._day = self._today()
            self.used_today = 0

    @property
    def paused(self) -> bool:
        self._roll_day()
        return self._clock() < self._paused_until or bool(self._daily_limit and self.used_today >= self._daily_limit)

    @property
    def paused_by_budget(self) -> bool:
        """Пауза из-за исчерпанного бюджета шлюза: ни модель, ни эмбеддинги сейчас не ответят."""
        return self._clock() < self._budget_until

    def status(self) -> str:
        """Для журнала: сколько запросов сегодня и есть ли пауза."""
        text = f"запросов к модели сегодня {self.used_today}" + (f" из {self._daily_limit}" if self._daily_limit else "")
        left = self._paused_until - self._clock()
        if left > 0:
            text += f", пауза еще {left / 60:.0f} мин: {self._pause_reason}"
        elif self._daily_limit and self.used_today >= self._daily_limit:
            text += ", дневной лимит исчерпан"
        return text

    async def acquire(self) -> None:
        """Дождаться своей очереди; во время паузы или после дневного лимита – ModelPaused."""
        async with self._lock:
            self._roll_day()
            left = self._paused_until - self._clock()
            if left > 0:
                raise ModelPaused(f"обращения к модели приостановлены еще на {left / 60:.0f} мин: {self._pause_reason}")
            if self._daily_limit and self.used_today >= self._daily_limit:
                raise ModelPaused(f"исчерпан дневной лимит запросов к модели ({self._daily_limit})")
            wait = self._next - self._clock()
            if wait > 0:
                await self._sleep(wait)
            self._next = self._clock() + self._interval
            self.used_today += 1

    def success(self) -> None:
        self._denied = 0
        self._failures = 0

    def rate_limited(self, retry_after: float = 0.0) -> None:
        self._pause(max(retry_after, self._pause_rate), "шлюз ответил «слишком много запросов» (429)")

    def denied(self, status: int) -> None:
        self._denied += 1
        if self._denied >= self._denied_to_pause:
            self._pause(self._pause_denied, f"шлюз отказывает в доступе ({status}) {self._denied} раза подряд")

    def failed(self, status: int | None) -> None:
        self._failures += 1
        if self._failures >= self._failures_to_pause:
            what = f"ответ {status}" if status else "нет ответа"
            self._pause(self._pause_rate, f"модель недоступна {self._failures} раз подряд ({what})")

    def budget_exceeded(self) -> None:
        self._pause(self._pause_budget, "шлюз исчерпал бюджет расходов, ждем его обновления")
        self._budget_until = max(self._budget_until, self._clock() + self._pause_budget)

    def _pause(self, seconds: float, reason: str) -> None:
        until = self._clock() + seconds
        if until > self._paused_until:
            self._paused_until = until
            self._pause_reason = reason
            logger.warning("Обращения к модели приостановлены на %.0f мин: %s. Статьи пока сохраняются без "
                           "выжимки, догонялка разметит их после паузы", seconds / 60, reason)
        self._denied = 0
        self._failures = 0

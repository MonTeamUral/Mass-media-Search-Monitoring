"""Обработка одной новости: выжимка и отрасли, сверка выжимки, приоритет, вектор, запись результата."""

import asyncio
import enum
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol, TypeVar

from app.config import Settings
from app.db import NewsRow
from app.errors import AuthError, BadResponseError, PermanentError, TransientError
from app.llm import Annotation, SummaryCheck
from app.priority import OFFICIAL, confirm_region, priority

logger = logging.getLogger(__name__)

# В вектор идёт начало статьи: длиннее 1024 токенов embedder обрезает сам, важное должно быть в начале
EMBEDDING_ARTICLE_CHARS = 2000

T = TypeVar("T")


class Repo(Protocol):
    async def claim(self, news_id: int, include_unsummarized: bool) -> NewsRow | None: ...
    async def release(self, row: NewsRow) -> None: ...
    async def mark_skipped(self, news_id: int, reason: str) -> None: ...
    async def mark_failed(self, news_id: int, reason: str) -> None: ...
    async def save_indexed(
        self, news_id: int, summary: str | None, industry_codes: list[str],
        embedding: list[float], embedding_model: str, assessment: "Assessment | None", note: str | None = None,
    ) -> None: ...


class Embedder(Protocol):
    @property
    def model(self) -> str: ...
    async def embed(self, texts: list[str]) -> list[list[float]]: ...


class Annotator(Protocol):
    async def annotate(self, title: str, content: str, source: str,
                       feedback: list[str] | None = None) -> tuple[Annotation, int]: ...
    async def verify(self, title: str, content: str, summary: str) -> tuple[SummaryCheck, int]: ...


class Outcome(enum.Enum):
    INDEXED = "indexed"
    SKIPPED = "skipped"
    FAILED = "failed"
    # новость уже обработана или не найдена: GigaChat не вызывался
    ALREADY_DONE = "already_done"


@dataclass
class Assessment:
    """Приоритет и сверка выжимки: пишутся в news вместе с выжимкой."""
    priority: str
    reasons: list[str]
    factors: list[str]
    # ok или issues; None, если модель не ответила на сверку
    summary_check: str | None
    summary_issues: list[str]


@dataclass
class Result:
    outcome: Outcome
    reason: str | None = None
    tokens: int = 0


def embedding_text(row: NewsRow, summary: str | None) -> str:
    parts = [row.title.strip(), (summary or "").strip(), row.content.strip()[:EMBEDDING_ARTICLE_CHARS]]
    return "\n\n".join(part for part in parts if part)


class Processor:
    def __init__(
        self,
        repo: Repo,
        embedder: Embedder,
        annotator: Annotator | None,
        settings: Settings,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._repo = repo
        self._embedder = embedder
        # None: ключа GigaChat нет, считаются только векторы
        self._annotator = annotator
        self._settings = settings
        self._sleep = sleep

    async def process(self, news_id: int) -> Result:
        row = await self._repo.claim(news_id, include_unsummarized=self._annotator is not None)
        if row is None:
            return Result(Outcome.ALREADY_DONE)

        if len(row.content.strip()) < self._settings.min_text_length:
            reason = f"текст короче {self._settings.min_text_length} символов"
            await self._repo.mark_skipped(row.id, reason)
            return Result(Outcome.SKIPPED, reason)

        try:
            annotation, assessment, tokens, note = None, None, 0, None
            if self._annotator is not None:
                try:
                    annotation, assessment, tokens = await self._annotate_and_check(row)
                except BadResponseError as exc:
                    # Модель дважды ответила не по схеме: так GigaChat отвечает на политические и военные темы,
                    # отказом текстом вместо JSON. Статья все равно попадает в поиск по вектору, без выжимки
                    # и приоритета; причина пишется в last_error, и догонялка не ставит статью в очередь снова
                    note = f"выжимки нет: {exc}"
                    logger.info("Новость %s: модель не составила выжимку, сохраняю без нее: %s", row.id, exc)
            summary = annotation.summary if annotation else None
            vectors = await self._with_retries(
                lambda: self._embedder.embed([embedding_text(row, summary)])
            )
            await self._repo.save_indexed(
                row.id,
                summary,
                annotation.industry_codes if annotation else [],
                vectors[0],
                self._embedder.model,
                assessment,
                note,
            )
            return Result(Outcome.INDEXED, reason=note, tokens=tokens)
        except AuthError:
            # ключ неверный: новость ни при чём, возвращаем её как было
            await self._repo.release(row)
            raise
        except (TransientError, PermanentError, BadResponseError) as exc:
            reason = str(exc)
            await self._repo.mark_failed(row.id, reason)
            return Result(Outcome.FAILED, reason)

    async def _annotate_and_check(self, row: NewsRow) -> tuple[Annotation, Assessment, int]:
        """Разметка, сверка выжимки со статьей и приоритет.

        Если сверка нашла в выжимке факты, которых нет в статье, выжимка пишется заново с этими замечаниями
        и сверяется еще раз. Сохраняется последний вариант, а оставшиеся расхождения видны в кабинете.
        """
        annotation, tokens = await self._annotate(row)
        check, spent = await self._verify(row, annotation.summary)
        tokens += spent
        if check is not None and not check.ok:
            logger.info("Новость %s: сверка нашла расхождения в выжимке, пишу заново: %s", row.id, check.issues)
            try:
                annotation, spent = await self._annotate(row, check.issues)
            except BadResponseError as exc:
                # новая выжимка не получилась: остается первая, с замечаниями сверки
                logger.warning("Новость %s: новая выжимка не получилась, остается прежняя: %s", row.id, exc)
            else:
                tokens += spent
                check, spent = await self._verify(row, annotation.summary)
                tokens += spent

        factors = (confirm_region(annotation.flags, row.title, row.content)
                   + ([OFFICIAL] if row.source_trust == OFFICIAL else []))
        assessment = Assessment(
            priority=priority(factors),
            reasons=annotation.reasons,
            factors=factors,
            summary_check=None if check is None else "ok" if check.ok else "issues",
            summary_issues=check.issues if check is not None else [],
        )
        return annotation, assessment, tokens

    async def _annotate(self, row: NewsRow, feedback: list[str] | None = None) -> tuple[Annotation, int]:
        # кривой ответ модели повторяется один раз
        def call():
            return self._annotator.annotate(row.title, row.content, row.source_label, feedback)

        try:
            return await self._with_retries(call)
        except BadResponseError as exc:
            logger.info("Новость %s: кривой ответ GigaChat, повторяю: %s", row.id, exc)
            return await self._with_retries(call)

    async def _verify(self, row: NewsRow, summary: str) -> tuple[SummaryCheck | None, int]:
        """Сверка выжимки. Она вспомогательная: если модель не ответила, выжимка сохраняется непроверенной."""
        try:
            return await self._with_retries(lambda: self._annotator.verify(row.title, row.content, summary))
        except (TransientError, PermanentError, BadResponseError) as exc:
            logger.warning("Новость %s: сверка выжимки не удалась, выжимка останется непроверенной: %s", row.id, exc)
            return None, 0

    async def _with_retries(self, call: Callable[[], Awaitable[T]]) -> T:
        """Повторяет вызов при временных сбоях с растущей паузой."""
        for attempt in range(1, self._settings.max_attempts + 1):
            try:
                return await call()
            except TransientError as exc:
                if attempt == self._settings.max_attempts:
                    raise
                delay = max(exc.retry_after, self._settings.retry_base_delay * 2 ** (attempt - 1))
                logger.info("Временный сбой (%s), попытка %s, жду %.0f с", exc, attempt, delay)
                await self._sleep(delay)
        raise AssertionError("недостижимо")

"""Обработка одной новости: выжимка, отрасли и темы, сверка выжимки, регионы, приоритет, вектор, запись результата."""

import asyncio
import enum
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Protocol, TypeVar

from app.config import Settings
from app.db import NewsRow
from app.errors import AuthError, BadResponseError, BudgetExceeded, ModelPaused, PermanentError, TransientError
from app.gate import ModelGate
from app.llm import ANNOTATION_VERSION, Annotation, SummaryCheck
from app.priority import OFFICIAL, Scale, score
from app.regions import article_regions, candidates

logger = logging.getLogger(__name__)

# В вектор идёт начало статьи: длиннее 1024 токенов embedder обрезает сам, важное должно быть в начале
EMBEDDING_ARTICLE_CHARS = 2000

T = TypeVar("T")


class Repo(Protocol):
    async def claim(self, news_id: int, include_unsummarized: bool, version: int = 0) -> NewsRow | None: ...
    async def release(self, row: NewsRow) -> None: ...
    async def mark_skipped(self, news_id: int, reason: str) -> None: ...
    async def mark_failed(self, news_id: int, reason: str) -> None: ...
    async def save_indexed(
        self, news_id: int, summary: str | None, industry_codes: list[str],
        embedding: list[float], embedding_model: str, assessment: "Assessment | None", regions: list[str],
        note: str | None = None, coverage: int | None = None,
    ) -> None: ...
    async def event_neighbors(self, news_id: int, published_at, embedding: list[float],
                              publisher: str) -> tuple[int, list[int]]: ...
    async def raise_coverage(self, ids: list[int], coverage: int) -> None: ...
    async def topic_by_name(self, name: str) -> int | None: ...
    async def nearest_topic(self, embedding: list[float]) -> tuple[int, str, float] | None: ...
    async def add_topic(self, name: str, embedding: list[float]) -> int: ...


class Embedder(Protocol):
    @property
    def model(self) -> str: ...
    async def embed(self, texts: list[str]) -> list[list[float]]: ...


class Annotator(Protocol):
    async def annotate(self, title: str, content: str, source: str, feedback: list[str] | None = None,
                       places: dict[str, str] | None = None) -> tuple[Annotation, int]: ...
    async def verify(self, title: str, content: str, summary: str) -> tuple[SummaryCheck, int]: ...


class Outcome(enum.Enum):
    INDEXED = "indexed"
    SKIPPED = "skipped"
    FAILED = "failed"
    # новость уже обработана или не найдена: GigaChat не вызывался
    ALREADY_DONE = "already_done"
    # бюджет шлюза исчерпан: новость осталась как была и будет обработана после его обновления
    DEFERRED = "deferred"


@dataclass
class Assessment:
    """Приоритет, зарубежье, темы и сверка выжимки: пишутся в news вместе с выжимкой."""
    # high, medium или low по общему баллу: старое поле news.priority
    priority: str
    # баллы 1–10: для страны и для региона статьи (app/priority.py) и сырые баллы, из которых они получены
    score: int
    score_local: int
    # ответы модели, из которых сложились баллы
    answers: dict
    reasons: list[str]
    factors: list[str]
    abroad: str
    # ok или issues; None, если модель не ответила на сверку
    summary_check: str | None
    summary_issues: list[str]
    topic_ids: list[int] = field(default_factory=list)
    version: int = ANNOTATION_VERSION
    raw: float = 0.0
    raw_local: float = 0.0
    estimated: bool = False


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
        region_names: dict[str, str] | None = None,
        gate: ModelGate | None = None,
    ) -> None:
        self._repo = repo
        # ограничитель обращений к модели (app/gate.py): по нему видно, что бюджет шлюза исчерпан
        self._gate = gate
        self._embedder = embedder
        # None: модели нет, считаются только векторы и регионы по справочнику мест
        self._annotator = annotator
        self._settings = settings
        self._sleep = sleep
        # код региона → название из таблицы regions: так места статьи называются модели
        self._region_names = region_names or {}
        # шкала важности: обновляет app/rescale.py
        self.scale = Scale()

    async def process(self, news_id: int) -> Result:
        # бюджет шлюза исчерпан: ни модель, ни эмбеддинги не ответят. Новость не трогаем, ее поставит
        # в очередь догонялка, когда пауза кончится
        if self._gate is not None and self._gate.paused_by_budget:
            return Result(Outcome.DEFERRED, "бюджет шлюза исчерпан")
        row = await self._repo.claim(news_id, include_unsummarized=self._annotator is not None,
                                     version=ANNOTATION_VERSION)
        if row is None:
            return Result(Outcome.ALREADY_DONE)

        if len(row.content.strip()) < self._settings.min_text_length:
            reason = f"текст короче {self._settings.min_text_length} символов"
            await self._repo.mark_skipped(row.id, reason)
            return Result(Outcome.SKIPPED, reason)

        found = candidates(row.title, row.content)
        try:
            annotation, assessment, tokens, note = None, None, 0, None
            if self._annotator is not None:
                try:
                    annotation, assessment, tokens = await self._annotate_and_check(row, found)
                except BadResponseError as exc:
                    # Модель дважды ответила не по схеме: так GigaChat отвечает на политические и военные темы,
                    # отказом текстом вместо JSON. Статья все равно попадает в поиск по вектору, без выжимки
                    # и приоритета; причина пишется в last_error, и догонялка не ставит статью в очередь снова
                    note = f"выжимки нет: {exc}"
                    logger.info("Новость %s: модель не составила выжимку, сохраняю без нее: %s", row.id, exc)
                except ModelPaused as exc:
                    # Обращения к модели на паузе (app/gate.py): статья попадает в поиск по вектору, а выжимку
                    # и приоритет получит позже. last_error пустой – догонялка поставит ее в очередь после паузы
                    logger.info("Новость %s: сохраняю без выжимки, %s", row.id, exc)
            if annotation is not None:
                answers = annotation.answers
                regions = article_regions(found, annotation.regions, row.source_region, answers.abroad, answers.reach)
            else:
                regions = article_regions(found, None, row.source_region)
            summary = annotation.summary if annotation else None
            vectors = await self._with_retries(
                lambda: self._embedder.embed([embedding_text(row, summary)])
            )
            # резонанс: сколько разных изданий написали о том же событии
            coverage, neighbors = 1, []
            if row.published_at is not None:
                coverage, neighbors = await self._repo.event_neighbors(row.id, row.published_at, vectors[0],
                                                                       row.publisher)
            if annotation is not None and assessment is not None:
                self._apply_score(assessment, annotation, row, coverage)
            await self._repo.save_indexed(
                row.id,
                summary,
                annotation.industry_codes if annotation else [],
                vectors[0],
                self._embedder.model,
                assessment,
                regions,
                note,
                coverage,
            )
            await self._repo.raise_coverage(neighbors, coverage)
            return Result(Outcome.INDEXED, reason=note, tokens=tokens)
        except AuthError:
            # ключ неверный: новость ни при чём, возвращаем её как было
            await self._repo.release(row)
            raise
        except BudgetExceeded as exc:
            # бюджет шлюза исчерпан (ответила модель или эмбеддинги): новость возвращается как была, без отметки
            # о неудаче, обращения встают на паузу. Раньше такие статьи помечались failed и оставались без вектора
            await self._repo.release(row)
            if self._gate is not None:
                self._gate.budget_exceeded()
            return Result(Outcome.DEFERRED, str(exc))
        except (TransientError, PermanentError, BadResponseError) as exc:
            reason = str(exc)
            await self._repo.mark_failed(row.id, reason)
            return Result(Outcome.FAILED, reason)

    async def _annotate_and_check(self, row: NewsRow, found: list[str]) -> tuple[Annotation, Assessment, int]:
        """Разметка, сверка выжимки, приоритет и темы.

        Если сверка нашла в выжимке факты, которых нет в статье, выжимка пишется заново с этими замечаниями
        и сверяется еще раз. Сохраняется последний вариант, а оставшиеся расхождения видны в кабинете.
        """
        places = {code: self._region_names[code] for code in found if code in self._region_names}
        annotation, tokens = await self._annotate(row, places)
        check, spent = await self._verify(row, annotation.summary)
        tokens += spent
        if check is not None and not check.ok:
            logger.info("Новость %s: сверка нашла расхождения в выжимке, пишу заново: %s", row.id, check.issues)
            try:
                annotation, spent = await self._annotate(row, places, check.issues)
            except (BadResponseError, ModelPaused) as exc:
                # новая выжимка не получилась: остается первая, с замечаниями сверки
                logger.warning("Новость %s: новая выжимка не получилась, остается прежняя: %s", row.id, exc)
            else:
                tokens += spent
                check, spent = await self._verify(row, annotation.summary)
                tokens += spent

        answers = annotation.answers.as_dict()
        if annotation.decision:
            answers["decision"] = annotation.decision
        assessment = Assessment(
            priority="low",
            score=1,
            score_local=1,
            answers=answers,
            reasons=annotation.reasons,
            factors=[],
            abroad=annotation.answers.abroad,
            summary_check=None if check is None else "ok" if check.ok else "issues",
            summary_issues=check.issues if check is not None else [],
            topic_ids=await self._topic_ids(annotation.topics),
        )
        self._apply_score(assessment, annotation, row, coverage=1)
        return annotation, assessment, tokens

    def _apply_score(self, assessment: Assessment, annotation: Annotation, row: NewsRow, coverage: int) -> None:
        """Баллы по ответам модели, резонансу и текущей шкале недели."""
        result = score(annotation.answers, row.source_trust == OFFICIAL, coverage, self.scale)
        assessment.priority, assessment.score, assessment.score_local = result.band, result.general, result.local
        assessment.factors, assessment.raw, assessment.raw_local = result.factors, result.raw, result.raw_local

    async def _topic_ids(self, names: list[str]) -> list[int]:
        """Темы статьи в справочнике тем: то же название, близкое по смыслу название или новая тема."""
        ids: list[int] = []
        for name in names:
            topic_id = await self._repo.topic_by_name(name)
            if topic_id is None:
                vector = (await self._with_retries(lambda: self._embedder.embed([name])))[0]
                nearest = await self._repo.nearest_topic(vector)
                if nearest and nearest[2] >= self._settings.topic_similarity:
                    logger.info("Тема «%s» сведена к «%s» (близость %.2f)", name, nearest[1], nearest[2])
                    topic_id = nearest[0]
                else:
                    topic_id = await self._repo.add_topic(name, vector)
            if topic_id not in ids:
                ids.append(topic_id)
        return ids

    async def _annotate(self, row: NewsRow, places: dict[str, str],
                        feedback: list[str] | None = None) -> tuple[Annotation, int]:
        # кривой ответ модели повторяется один раз
        def call():
            return self._annotator.annotate(row.title, row.content, row.source_label, feedback, places or None)

        try:
            return await self._with_retries(call)
        except BadResponseError as exc:
            logger.info("Новость %s: кривой ответ модели, повторяю: %s", row.id, exc)
            return await self._with_retries(call)

    async def _verify(self, row: NewsRow, summary: str) -> tuple[SummaryCheck | None, int]:
        """Сверка выжимки. Она вспомогательная: если модель не ответила, обращения на паузе или сверка
        выключена (summary_check), выжимка сохраняется непроверенной."""
        if not self._settings.summary_check:
            return None, 0
        try:
            return await self._with_retries(lambda: self._annotator.verify(row.title, row.content, summary))
        except (TransientError, PermanentError, BadResponseError, ModelPaused) as exc:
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

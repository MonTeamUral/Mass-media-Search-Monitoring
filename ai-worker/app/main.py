"""Воркер индексации: читает news_indexing, обрабатывает новости, раз в 10 минут догоняет застрявшие."""

import asyncio
import json
import logging
import signal
from collections import Counter

import aio_pika
from aio_pika.abc import AbstractIncomingMessage

from app.config import Settings
from app.db import Repository
from app.embedder import EmbeddingsClient
from app.errors import AuthError
from app.gate import ModelGate
from app.llm import ANNOTATION_VERSION, GigaChatAnnotator, OpenAICompatibleAnnotator
from app.processor import Outcome, Processor
from app.rescale import COVERAGE_BATCH, ESTIMATE_BATCH, Rescaler
from app.search import SearchAnnotator

logger = logging.getLogger("ai_worker")


class Worker:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._stats: Counter[str] = Counter()
        # новости, которые обрабатываются прямо сейчас: догонялка их не трогает
        self._in_flight: set[int] = set()
        self._stopped = asyncio.Event()
        self._auth_failed = False

    async def run(self) -> None:
        settings = self._settings
        repo = await Repository.connect(settings.database_url)
        embedder = EmbeddingsClient(settings.embeddings_endpoint, settings.embeddings_model, settings.embeddings_dim,
                                    settings.embeddings_key)

        # общий ограничитель обращений к модели: шлюз GigaChat банит по IP за частые запросы
        self._gate = ModelGate(
            settings.llm_rpm, settings.llm_daily_limit, settings.llm_pause_rate_sec, settings.llm_pause_denied_sec,
            settings.llm_denied_to_pause, settings.llm_failures_to_pause, settings.llm_pause_budget_sec,
        )
        annotator = None
        if settings.llm_provider == "openai":
            industries = await repo.industries()
            annotator = OpenAICompatibleAnnotator(settings, industries, gate=self._gate)
            logger.info("Модель %s через API в формате OpenAI (%s), отраслей в справочнике: %s",
                        settings.llm_model, settings.llm_base_url, len(industries))
        elif settings.llm_enabled:
            industries = await repo.industries()
            annotator = GigaChatAnnotator(settings, industries, gate=self._gate)
            logger.info("GigaChat включён: модель %s, отраслей в справочнике: %s",
                        settings.gigachat_model, len(industries))
        else:
            logger.warning("GIGACHAT_CREDENTIALS не задан: режим «только векторы», без выжимки и отраслей. "
                           "Когда ключ появится, воркер сам допишет выжимки к уже обработанным новостям")
        self._repo = repo
        self._processor = Processor(repo, embedder, annotator, settings, region_names=await repo.regions(),
                                    gate=self._gate)
        self._search = SearchAnnotator(repo, embedder, annotator, settings)
        self._rescaler = Rescaler(repo, settings)
        self._processor.scale = await self._rescaler.load()

        connection = await aio_pika.connect_robust(settings.amqp_url)
        channel = await connection.channel()
        # GigaChat обрабатывает запросы по одному, поэтому и сообщений на руках не больше лимита
        await channel.set_qos(prefetch_count=settings.gigachat_max_concurrency if annotator else 4)
        self._channel = channel
        self._queue = await channel.declare_queue(settings.queue, passive=True)
        self._consumer_tag = await self._queue.consume(self._on_message)
        logger.info("Слушаю очередь %s", settings.queue)

        tasks = [asyncio.create_task(self._catchup_loop()), asyncio.create_task(self._stats_loop()),
                 asyncio.create_task(self._search_loop()), asyncio.create_task(self._rescale_loop())]
        try:
            await self._stopped.wait()
        finally:
            for task in tasks:
                task.cancel()
            await connection.close()
            await embedder.aclose()
            if annotator:
                await annotator.aclose()
            await repo.close()
            self._log_stats()

    def stop(self) -> None:
        self._stopped.set()

    async def _on_message(self, message: AbstractIncomingMessage) -> None:
        try:
            news_id = int(json.loads(message.body)["news_id"])
        except (ValueError, KeyError, TypeError):
            logger.error("Сообщение не по контракту, отправляю в DLQ: %r", message.body[:200])
            await message.reject(requeue=False)
            return

        self._in_flight.add(news_id)
        try:
            result = await self._processor.process(news_id)
        except AuthError:
            await message.nack(requeue=True)
            await self._stop_consuming_on_auth()
            return
        except Exception:
            # например, недоступна база: сообщение вернётся в очередь, новость не теряется
            logger.exception("Новость %s: непредвиденная ошибка, сообщение возвращено в очередь", news_id)
            await asyncio.sleep(5)
            await message.nack(requeue=True)
            return
        finally:
            self._in_flight.discard(news_id)

        self._stats[result.outcome.value] += 1
        self._stats["tokens"] += result.tokens
        if result.outcome is Outcome.FAILED:
            logger.warning("Новость %s: failed, %s", news_id, result.reason)
            # отклонённое сообщение очередь сама переложит в news_indexing.dlq
            await message.reject(requeue=False)
        else:
            if result.outcome is Outcome.SKIPPED:
                logger.info("Новость %s: skipped, %s", news_id, result.reason)
            elif result.outcome is Outcome.DEFERRED:
                logger.info("Новость %s: отложена, %s", news_id, result.reason)
            await message.ack()

    async def _stop_consuming_on_auth(self) -> None:
        if self._auth_failed:
            return
        self._auth_failed = True
        await self._queue.cancel(self._consumer_tag)
        logger.error("GigaChat отклонил ключ (401). Обработка остановлена, новости остались в очереди. "
                     "Проверьте GIGACHAT_CREDENTIALS в .env и перезапустите ai-worker")

    async def _catchup_loop(self) -> None:
        settings = self._settings
        while True:
            try:
                await self._catchup()
            except Exception:
                logger.exception("Догонялка: ошибка, попробую в следующий раз")
            await asyncio.sleep(settings.catchup_interval_sec)

    async def _catchup(self) -> None:
        # бюджет шлюза исчерпан: статьи ждут его обновления, в очередь их ставить незачем
        if self._auth_failed or self._gate.paused_by_budget:
            return
        # пока очередь не разобрана, новые сообщения не добавляем, иначе архив задвоится
        queue = await self._channel.declare_queue(self._settings.queue, passive=True)
        if queue.declaration_result.message_count > 0:
            return
        ids = await self._repo.stale_ids(
            self._settings.catchup_new_after_min,
            self._settings.catchup_processing_after_min,
            # пока обращения к модели на паузе, статьи без выжимки не ставятся в очередь: модель их не разметит
            include_unsummarized=self._settings.llm_enabled and not self._gate.paused,
            limit=self._settings.catchup_batch,
            failed_attempts=self._settings.catchup_failed_attempts,
            version=ANNOTATION_VERSION,
            reannotate_days=self._settings.reannotate_days,
        )
        ids = [news_id for news_id in ids if news_id not in self._in_flight]
        for news_id in ids:
            await self._channel.default_exchange.publish(
                aio_pika.Message(
                    json.dumps({"news_id": news_id}).encode(),
                    content_type="application/json",
                    delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                ),
                routing_key=self._settings.queue,
            )
        if ids:
            logger.info("Догонялка: заново поставлено в очередь %s новостей", len(ids))

    async def _search_loop(self) -> None:
        """Разметка поисковых запросов жителей: каждые search_interval_sec, пока есть неразмеченные."""
        while True:
            try:
                if not self._auth_failed and not self._gate.paused:
                    stats = await self._search.run_once()
                    if any(stats.values()):
                        logger.info("Поисковые запросы: адреса сайтов %s, размечено моделью %s, не удалось %s, "
                                    "токенов %s", stats["site"], stats["labeled"], stats["failed"], stats["tokens"])
                        self._stats["tokens"] += stats["tokens"]
                        # пачка была полной: остальные не ждут следующего прохода
                        if stats["site"] + stats["labeled"] + stats["failed"] >= self._settings.search_batch:
                            continue
            except AuthError:
                await self._stop_consuming_on_auth()
            except Exception:
                logger.exception("Поисковые запросы: ошибка, попробую в следующий раз")
            await asyncio.sleep(self._settings.search_interval_sec)

    async def _rescale_loop(self) -> None:
        """Резонанс, оценка статей без ответов модели и шкала важности (app/rescale.py)."""
        while True:
            delay = self._settings.rescale_interval_sec
            try:
                stats = await self._rescaler.run_once()
                self._processor.scale = self._rescaler.scale
                logger.info("Шкала важности: статей недели %s, баллы изменились у %s, резонанс посчитан у %s, "
                            "оценено по похожим %s, за %.0f с", stats.articles, stats.changed, stats.coverage,
                            stats.estimated, stats.seconds)
                # пачка резонанса или оценок была полной (первый запуск после выкладки): следующая сразу
                if stats.coverage >= COVERAGE_BATCH or stats.estimated >= ESTIMATE_BATCH:
                    delay = 5
            except Exception:
                logger.exception("Шкала важности: ошибка, попробую в следующий раз")
            await asyncio.sleep(delay)

    async def _stats_loop(self) -> None:
        last = Counter()
        while True:
            await asyncio.sleep(self._settings.stats_interval_sec)
            if self._stats != last:
                self._log_stats()
                last = self._stats.copy()

    def _log_stats(self) -> None:
        stats = self._stats
        logger.info(
            "Итого: обработано %s, пропущено %s, ошибок %s, уже были готовы %s, токенов модели %s; %s",
            stats["indexed"], stats["skipped"], stats["failed"], stats["already_done"], stats["tokens"],
            self._gate.status(),
        )


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    worker = Worker(Settings())
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, worker.stop)
        except NotImplementedError:
            # Windows: остановка по Ctrl+C через KeyboardInterrupt
            pass
    await worker.run()


if __name__ == "__main__":
    asyncio.run(main())

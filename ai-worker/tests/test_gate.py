"""Ограничитель обращений к модели: темп, паузы после отказов, дневной лимит, и как его слушаются
разметка статей, сверка выжимок и поисковые запросы."""

import json
from datetime import date

import httpx
import pytest

from app.config import Settings
from app.errors import BudgetExceeded, ModelPaused, PermanentError, TransientError
from app.gate import ModelGate
from app.llm import OpenAICompatibleAnnotator
from app.processor import Outcome, Processor
from app.search import QueryRow, SearchAnnotator
from tests.test_processor import GOOD, FakeAnnotator, FakeEmbedder, FakeRepo, make_row
from tests.test_search import FakeRepo as FakeSearchRepo


class Clock:
    """Подставное время: sleep двигает часы, а не ждет."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []
        self.day = date(2026, 11, 8)

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def gate(clock: Clock, **values) -> ModelGate:
    return ModelGate(values.pop("rpm", 6), clock=clock, sleep=clock.sleep, today=lambda: clock.day, **values)


async def test_requests_go_at_steady_pace():
    clock = Clock()
    g = gate(clock, rpm=6)
    for _ in range(3):
        await g.acquire()
    # первый сразу, дальше раз в 10 секунд
    assert clock.slept == [10.0, 10.0]
    clock.now += 30
    await g.acquire()
    assert clock.slept == [10.0, 10.0]
    assert g.used_today == 4


async def test_no_limit_when_rpm_is_zero():
    clock = Clock()
    g = gate(clock, rpm=0)
    for _ in range(5):
        await g.acquire()
    assert clock.slept == []


async def test_rate_limit_pauses_all_requests():
    clock = Clock()
    g = gate(clock, pause_rate_sec=300)
    g.rate_limited(retry_after=20)
    assert g.paused
    with pytest.raises(ModelPaused):
        await g.acquire()
    # шлюз просит подождать дольше настройки – ждем, сколько он просит
    clock.now += 299
    assert g.paused
    clock.now += 2
    assert not g.paused
    await g.acquire()
    g.rate_limited(retry_after=900)
    clock.now += 600
    assert g.paused


async def test_denied_twice_in_row_pauses_long():
    clock = Clock()
    g = gate(clock, pause_denied_sec=1800, denied_to_pause=2)
    g.denied(403)
    assert not g.paused
    g.success()
    g.denied(403)
    assert not g.paused
    g.denied(403)
    assert g.paused and "403" in g.status()
    clock.now += 1799
    assert g.paused
    clock.now += 2
    assert not g.paused


async def test_failures_in_row_pause():
    clock = Clock()
    g = gate(clock, failures_to_pause=3, pause_rate_sec=300)
    for _ in range(2):
        g.failed(None)
    assert not g.paused
    g.failed(502)
    assert g.paused and "502" in g.status()


async def test_daily_limit_resets_next_day():
    clock = Clock()
    g = gate(clock, rpm=0, daily_limit=2)
    await g.acquire()
    await g.acquire()
    assert g.paused
    with pytest.raises(ModelPaused, match="дневной лимит"):
        await g.acquire()
    clock.day = date(2026, 11, 9)
    assert not g.paused
    await g.acquire()
    assert g.used_today == 1


# --- шлюз в формате OpenAI: коды ответов доходят до ограничителя ---

SETTINGS = Settings(database_url="postgresql://x", amqp_url="amqp://x", llm_provider="openai")


def annotator_with(responses: list[httpx.Response], g: ModelGate) -> tuple[OpenAICompatibleAnnotator, list]:
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return responses.pop(0)

    return OpenAICompatibleAnnotator(SETTINGS, {"other": "Прочее"}, transport=httpx.MockTransport(handler),
                                     gate=g), seen


async def test_429_with_retry_after_pauses_gate():
    clock = Clock()
    g = gate(clock, pause_rate_sec=60)
    annotator, seen = annotator_with([httpx.Response(429, headers={"Retry-After": "120"}, json={})], g)
    with pytest.raises(TransientError) as error:
        await annotator.verify("Заголовок", "текст", "выжимка")
    assert (error.value.status, error.value.retry_after) == (429, 120.0)
    with pytest.raises(ModelPaused):
        await annotator.verify("Заголовок", "текст", "выжимка")
    # во время паузы запрос до шлюза не доходит
    assert len(seen) == 1
    clock.now += 121
    assert not g.paused


async def test_403_counts_as_denied():
    clock = Clock()
    g = gate(clock, denied_to_pause=2)
    annotator, seen = annotator_with([httpx.Response(403, text="forbidden"), httpx.Response(403, text="forbidden")], g)
    for _ in range(2):
        with pytest.raises(PermanentError) as error:
            await annotator.verify("Заголовок", "текст", "выжимка")
        assert error.value.status == 403
    assert g.paused


async def test_success_resets_failures():
    clock = Clock()
    g = gate(clock, failures_to_pause=2)
    ok = httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": true, "issues": []}'},
                                                "finish_reason": "stop"}], "usage": {"total_tokens": 5}})
    annotator, _ = annotator_with([httpx.Response(502, json={}), ok, httpx.Response(502, json={})], g)
    with pytest.raises(TransientError):
        await annotator.verify("З", "т", "в")
    await annotator.verify("З", "т", "в")
    with pytest.raises(TransientError):
        await annotator.verify("З", "т", "в")
    assert not g.paused


# --- статьи и поисковые запросы во время паузы ---

def processor_with(repo, annotator, **values) -> Processor:
    settings = Settings(database_url="postgresql://x", amqp_url="amqp://x", gigachat_credentials="key", **values)

    async def no_sleep(delay):
        pass

    return Processor(repo, FakeEmbedder(), annotator, settings, sleep=no_sleep)


async def test_paused_model_saves_article_without_summary_for_later():
    repo = FakeRepo(make_row())
    result = await processor_with(repo, FakeAnnotator(ModelPaused("пауза"))).process(1)
    assert result.outcome is Outcome.INDEXED
    assert repo.saved["summary"] is None and repo.assessment is None
    # причина не пишется: иначе догонялка не вернет статью на разметку после паузы
    assert repo.note is None


async def test_paused_check_keeps_summary_unchecked():
    repo = FakeRepo(make_row())
    annotator = FakeAnnotator(GOOD, checks=[ModelPaused("пауза")])
    await processor_with(repo, annotator).process(1)
    assert repo.saved["summary"] == GOOD.summary
    assert repo.assessment.summary_check is None


async def test_summary_check_can_be_turned_off():
    repo = FakeRepo(make_row())
    annotator = FakeAnnotator(GOOD)
    await processor_with(repo, annotator, summary_check=False).process(1)
    assert annotator.verify_calls == 0 and repo.assessment.summary_check is None


class PausedSearchAnnotator:
    def __init__(self) -> None:
        self.calls = 0

    async def complete_json(self, system, user, name, schema):
        self.calls += 1
        raise ModelPaused("пауза")


async def test_search_queries_wait_during_pause():
    repo = FakeSearchRepo([QueryRow(n, f"запрос {n}") for n in range(1, 20)])
    annotator = PausedSearchAnnotator()
    settings = Settings(database_url="postgresql://x", amqp_url="amqp://x", search_batch_size=5)
    stats = await SearchAnnotator(repo, FakeEmbedder(), annotator, settings).run_once()
    # первая пачка наткнулась на паузу – остальные не трогаются и попытки не тратятся
    assert annotator.calls == 1
    assert stats["failed"] == 0 and not repo.failed and not repo.saved


# --- бюджет шлюза исчерпан ---

BUDGET = {"error": {"message": "Budget has been exceeded! Current cost: 50.3, Max budget: 50.0",
                    "type": "budget_exceeded", "code": "422"}}


async def test_budget_exceeded_pauses_gate_until_reset():
    clock = Clock()
    g = gate(clock, pause_budget_sec=1800)
    annotator, _ = annotator_with([httpx.Response(422, json=BUDGET)], g)
    with pytest.raises(BudgetExceeded):
        await annotator.verify("З", "т", "в")
    assert g.paused and g.paused_by_budget
    with pytest.raises(ModelPaused):
        await g.acquire()
    clock.now += 1801
    assert not g.paused and not g.paused_by_budget


async def test_budget_exceeded_defers_article_instead_of_failing():
    clock = Clock()
    g = gate(clock)
    repo = FakeRepo(make_row())
    settings = Settings(database_url="postgresql://x", amqp_url="amqp://x", gigachat_credentials="key")

    async def no_sleep(delay):
        pass

    # эмбеддинги идут через тот же шлюз: бюджет кончился посреди обработки статьи
    embedder = FakeEmbedder([BudgetExceeded("шлюз исчерпал бюджет расходов (422)")])
    processor = Processor(repo, embedder, FakeAnnotator(GOOD), settings, sleep=no_sleep, gate=g)
    result = await processor.process(1)
    # статья возвращена как была, без отметки о неудаче; обращения на паузе
    assert result.outcome is Outcome.DEFERRED
    assert repo.released and repo.status == "new" and repo.reason is None
    assert g.paused_by_budget
    # пока пауза, следующие статьи не трогаются вовсе
    repo.released = False
    assert (await processor.process(2)).outcome is Outcome.DEFERRED
    assert not repo.released and repo.saved is None

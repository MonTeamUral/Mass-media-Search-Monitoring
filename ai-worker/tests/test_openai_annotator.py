"""Модель с API в формате OpenAI вместо SDK GigaChat."""

import json

import httpx
import pytest

from app.config import Settings
from app.errors import AuthError, BadResponseError, PermanentError, TransientError
from app.llm import OpenAICompatibleAnnotator

INDUSTRIES = {"finance": "Финансы и банки", "other": "Прочее"}
SETTINGS = Settings(database_url="postgresql://x", amqp_url="amqp://x", llm_provider="openai")


def annotator_answering(status: int, body: dict | None = None) -> tuple[OpenAICompatibleAnnotator, list]:
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        return httpx.Response(status, json=body or {})

    return OpenAICompatibleAnnotator(SETTINGS, INDUSTRIES, transport=httpx.MockTransport(handler)), requests


def completion(content: str, finish_reason: str = "stop") -> dict:
    return {"choices": [{"message": {"content": content}, "finish_reason": finish_reason}],
            "usage": {"total_tokens": 321}}


FLAGS = {"authority": "federal", "reach": "country", "economy": "direct", "figures": True, "abroad": "no",
         "trivia": False, "topics": ["ключевая ставка"]}


async def test_parses_answer_and_sends_schema_with_industries():
    answer = json.dumps({"summary": "Банк России сохранил ставку.", "industry_codes": ["finance"], **FLAGS,
                         "reasons": ["Решение по ключевой ставке."]})
    annotator, requests = annotator_answering(200, completion(answer))

    annotation, tokens = await annotator.annotate("Ставка", "текст статьи", "Банк России (официальный источник)")

    assert annotation.industry_codes == ["finance"] and tokens == 321
    assert (annotation.answers.authority, annotation.answers.figures) == ("federal", True)
    assert annotation.topics == ["ключевая ставка"] and annotation.regions is None
    schema = requests[0]["response_format"]["json_schema"]["schema"]
    assert schema["properties"]["industry_codes"]["items"]["enum"] == ["finance", "other"]
    # мест в статье нет: модель о регионах не спрашивают
    assert "regions" not in schema["properties"]
    assert requests[0]["messages"][1]["content"].startswith("Источник: Банк России (официальный источник)")


async def test_places_go_to_schema_and_request():
    answer = json.dumps({"summary": "Тюмень выпустит облигации.", "industry_codes": ["finance"], **FLAGS,
                         "regions": ["Тюменская область"], "reasons": ["Госдолг региона."]})
    annotator, requests = annotator_answering(200, completion(answer))

    annotation, _ = await annotator.annotate("Облигации", "текст", "ТАСС (СМИ)",
                                             places={"72": "Тюменская область", "66": "Свердловская область"})

    assert annotation.regions == ["72"]
    schema = requests[0]["response_format"]["json_schema"]["schema"]
    assert schema["properties"]["regions"]["items"]["enum"] == ["Тюменская область", "Свердловская область"]
    assert "Места статьи (для regions): Тюменская область; Свердловская область." in requests[0]["messages"][1]["content"]


async def test_feedback_from_check_goes_to_model():
    answer = json.dumps({"summary": "Ставка сохранена.", "industry_codes": ["finance"], **FLAGS, "reasons": ["Ставка."]})
    annotator, requests = annotator_answering(200, completion(answer))

    await annotator.annotate("Ставка", "текст", "ТАСС (СМИ)", feedback=["В статье нет ставки 25%."])

    assert "В статье нет ставки 25%." in requests[0]["messages"][1]["content"]


async def test_verify_parses_issues():
    answer = json.dumps({"ok": False, "issues": ["В статье ставка 14%, а не 25%."]})
    annotator, requests = annotator_answering(200, completion(answer))

    check, tokens = await annotator.verify("Ставка", "Ставка 14%.", "Ставка 25%.")

    assert not check.ok and check.issues == ["В статье ставка 14%, а не 25%."] and tokens == 321
    assert requests[0]["messages"][1]["content"].endswith("Выжимка:\nСтавка 25%.")


@pytest.mark.parametrize("status, error", [(401, AuthError), (429, TransientError), (503, TransientError),
                                           (400, PermanentError)])
async def test_http_errors_map_to_worker_errors(status, error):
    annotator, _ = annotator_answering(status)

    with pytest.raises(error):
        await annotator.annotate("Ставка", "текст", "ТАСС (СМИ)")


async def test_cut_answer_is_bad_response():
    annotator, _ = annotator_answering(200, completion('{"summary": "Банк', finish_reason="length"))

    with pytest.raises(BadResponseError):
        await annotator.annotate("Ставка", "текст", "ТАСС (СМИ)")

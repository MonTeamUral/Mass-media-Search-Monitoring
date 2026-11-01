"""ТЕСТОВАЯ ВЕРСИЯ: модель с API в формате OpenAI вместо GigaChat."""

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


async def test_parses_answer_and_sends_schema_with_industries():
    answer = json.dumps({"summary": "Банк России сохранил ставку.", "industry_codes": ["finance"]})
    annotator, requests = annotator_answering(200, completion(answer))

    annotation, tokens = await annotator.annotate("Ставка", "текст статьи")

    assert annotation.industry_codes == ["finance"] and tokens == 321
    schema = requests[0]["response_format"]["json_schema"]["schema"]
    assert schema["properties"]["industry_codes"]["items"]["enum"] == ["finance", "other"]


@pytest.mark.parametrize("status, error", [(401, AuthError), (429, TransientError), (503, TransientError),
                                           (400, PermanentError)])
async def test_http_errors_map_to_worker_errors(status, error):
    annotator, _ = annotator_answering(status)

    with pytest.raises(error):
        await annotator.annotate("Ставка", "текст")


async def test_cut_answer_is_bad_response():
    annotator, _ = annotator_answering(200, completion('{"summary": "Банк', finish_reason="length"))

    with pytest.raises(BadResponseError):
        await annotator.annotate("Ставка", "текст")

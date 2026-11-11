import json

import httpx
import pytest

from app.api import Api, ApiError, Unauthorized, params_list


def api_with(handler) -> Api:
    return Api("http://backend:8000/api", transport=httpx.MockTransport(handler))


def test_params_repeat_lists_and_skip_none():
    assert params_list({"region": ["66", "74"], "min_score": 7, "q": None}) == [
        ("region", "66"), ("region", "74"), ("min_score", "7")]


async def test_get_sends_key_and_params():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("Authorization")
        seen["client"] = request.headers.get("X-Client")
        return httpx.Response(200, json={"items": [], "total": 0})

    api = api_with(handler)
    await api.news("msmm_key", date_from="2026-11-07", min_score=7)
    assert seen["url"] == "http://backend:8000/api/news?date_from=2026-11-07&min_score=7"
    assert seen["auth"] == "Bearer msmm_key"
    # журнал действий backend отличает бота по заголовку
    assert seen["client"] == "bot"
    await api.news(None)
    assert seen["auth"] is None


async def test_errors_carry_message_from_api():
    def handler(request):
        if request.url.path.endswith("/me"):
            return httpx.Response(401, json={"error": {"code": "unauthorized", "message": "Сеанс истёк"}})
        return httpx.Response(422, json={"error": {"code": "unknown_region", "message": "Такого региона нет"}})

    api = api_with(handler)
    with pytest.raises(Unauthorized):
        await api.me("msmm_bad")
    with pytest.raises(ApiError) as error:
        await api.queries(None, region="00")
    assert error.value.status == 422 and error.value.message == "Такого региона нет"


async def test_network_error_is_api_error():
    def handler(request):
        raise httpx.ConnectError("нет связи")

    with pytest.raises(ApiError) as error:
        await api_with(handler).regions()
    assert error.value.status == 0


def sse(*events) -> str:
    return "".join(f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n" for name, data in events)


async def test_chat_collects_stream():
    statuses = []
    body = sse(("status", {"text": "Ищу в интернете: бензин"}),
               ("sources", [{"n": 1, "kind": "article", "id": 3, "title": "Статья", "source": "РБК"}]),
               ("delta", {"text": "Black"}), ("reset", {}),
               ("delta", {"text": "Цены "}), ("delta", {"text": "растут [1]"}), ("done", {}))

    def handler(request):
        assert json.loads(request.content) == {"messages": [{"role": "user", "content": "Что с бензином?"}],
                                               "article_ids": []}
        return httpx.Response(200, text=body, headers={"Content-Type": "text/event-stream"})

    async def on_status(text):
        statuses.append(text)

    answer = await api_with(handler).chat(None, [{"role": "user", "content": "Что с бензином?"}], on_status)
    assert answer.text == "Цены растут [1]"
    assert answer.sources[0]["id"] == 3
    assert statuses == ["Ищу в интернете: бензин"]


async def test_chat_error_event_and_http_error():
    def stream_error(request):
        return httpx.Response(200, text=sse(("error", {"message": "Модель сейчас недоступна."})))

    with pytest.raises(ApiError) as error:
        await api_with(stream_error).chat(None, [{"role": "user", "content": "?"}])
    assert error.value.message == "Модель сейчас недоступна."

    def http_error(request):
        return httpx.Response(503, json={"error": {"code": "embedder_unavailable", "message": "Поиск недоступен"}})

    with pytest.raises(ApiError) as error:
        await api_with(http_error).chat(None, [{"role": "user", "content": "?"}])
    assert error.value.message == "Поиск недоступен"

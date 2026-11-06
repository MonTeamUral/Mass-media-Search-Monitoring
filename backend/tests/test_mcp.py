"""MCP: авторизация по ключу, инструменты и транспорт /mcp.

Инструменты вызываются и напрямую (как функции, с подставленным пользователем), и через HTTP —
так видно и логику поиска, и что сервер реально отвечает по протоколу MCP.
"""

from datetime import date, timedelta

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from app import mcp_server
from app.config import settings
from tests.helpers import add_news, add_source, create_token, register, set_focus

MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


async def user_id_of(client, headers) -> int:
    return (await client.get("/api/me", headers=headers)).json()["id"]


async def search_as(user_id: int, query: str, **kwargs) -> dict:
    """Вызвать инструмент поиска от имени пользователя (как это делает McpAuth)."""
    reset = mcp_server.current_user_id.set(user_id)
    try:
        return await mcp_server.search_economic_news(query=query, **kwargs)
    finally:
        mcp_server.current_user_id.reset(reset)


async def important_as(user_id: int, **kwargs) -> dict:
    reset = mcp_server.current_user_id.set(user_id)
    try:
        return await mcp_server.get_important_news(**kwargs)
    finally:
        mcp_server.current_user_id.reset(reset)


@pytest.fixture
def server_focus(monkeypatch):
    """Сервер сам учитывает фокус: только отрасль пользователя, выше близкие к задаче (search_use_focus)."""
    monkeypatch.setattr(settings, "search_use_focus", True)


@pytest.fixture
async def news(db):
    """Набор новостей: газ (энергетика), ставка (финансы), сталь (металлургия), старая и необработанная."""
    source_id = await add_source(db, "ТАСС-тест")
    return {
        "gas": await add_news(db, source_id, "Поставки газа в Европу снизились", ["energy", "oil_gas"], days_ago=2),
        "gas_old": await add_news(db, source_id, "Газ: итоги прошлого квартала", ["energy"], days_ago=45),
        "rate": await add_news(db, source_id, "Центробанк сохранил ключевую ставку", ["finance", "macro"], days_ago=1),
        "steel": await add_news(db, source_id, "Металлурги сократили экспорт стали", ["metals"], days_ago=3),
        "raw": await add_news(db, source_id, "Газ: новость ещё не обработана", ["energy"], status="new"),
    }


# ---------- Авторизация (до MCP, ответ 401) ----------


async def test_mcp_without_token_is_401(client):
    response = await client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers=MCP_HEADERS)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"
    assert response.headers["www-authenticate"] == "Bearer"


async def test_mcp_with_jwt_instead_of_key_is_401(client):
    headers = await register(client)  # JWT кабинета — не ключ доступа

    response = await client.post("/mcp", json={}, headers={**MCP_HEADERS, **headers})

    assert response.status_code == 401


async def test_revoked_key_stops_working_immediately(client):
    headers = await register(client)
    key = await create_token(client, headers)
    auth = {**MCP_HEADERS, "Authorization": f"Bearer {key['token']}"}
    await client.delete(f"/api/tokens/{key['id']}", headers=headers)

    response = await client.post("/mcp", json={}, headers=auth)

    assert response.status_code == 401


async def test_valid_key_resolves_user_and_marks_usage(client):
    headers = await register(client)
    key = await create_token(client, headers)

    user_id = await mcp_server.authenticate_api_token(key["token"])

    assert user_id == await user_id_of(client, headers)
    listed = (await client.get("/api/tokens", headers=headers)).json()
    assert listed[0]["last_used_at"] is not None


# ---------- search_economic_news ----------


async def test_search_filters_by_user_industry_and_period(client, news, server_focus):
    headers = await register(client)
    await set_focus(client, headers, "energy", "Риски поставок газа")

    result = await search_as(await user_id_of(client, headers), "новости")

    ids = [item["id"] for item in result["results"]]
    assert ids == [news["gas"]]  # только энергетика, только indexed, только последние 30 дней
    assert result["focus"] == {"industry": "Энергетика", "task": "Риски поставок газа"}
    today = date.today()  # конец периода — «сегодня» по Москве, у компьютера может быть другой пояс
    assert result["period"]["to"] in {(today + timedelta(days=d)).isoformat() for d in (-1, 0, 1)}
    assert "note" not in result


async def test_result_has_link_and_contract_fields(client, news):
    headers = await register(client)
    await set_focus(client, headers, "energy", "")

    item = (await search_as(await user_id_of(client, headers), "газ"))["results"][0]

    assert set(item) == {
        "id", "title", "source", "source_trust", "published_at", "url", "summary", "summary_check", "priority",
        "priority_score", "priority_score_for_regions", "regions", "abroad", "priority_reasons", "industries",
        "excerpt", "relevance",
    }
    assert item["url"].startswith("https://")
    assert item["source"] == "ТАСС-тест"
    assert item["source_trust"] == "СМИ"
    assert item["published_at"].endswith("+03:00")
    assert 0 <= item["relevance"] <= 1


async def test_period_can_be_extended(client, news, server_focus):
    headers = await register(client)
    await set_focus(client, headers, "energy", "")

    result = await search_as(
        await user_id_of(client, headers), "газ", date_from=date.today() - timedelta(days=60)
    )

    assert {item["id"] for item in result["results"]} == {news["gas"], news["gas_old"]}


async def test_two_users_with_different_focus_get_different_results(client, news, server_focus):
    energy = await register(client, "energy@example.ru")
    finance = await register(client, "finance@example.ru")
    await set_focus(client, energy, "energy", "Поставки газа")
    await set_focus(client, finance, "finance", "Ключевая ставка")

    energy_ids = [i["id"] for i in (await search_as(await user_id_of(client, energy), "что нового"))["results"]]
    finance_ids = [i["id"] for i in (await search_as(await user_id_of(client, finance), "что нового"))["results"]]

    assert energy_ids == [news["gas"]]
    assert finance_ids == [news["rate"]]


async def test_task_raises_matching_news_without_industry_filter(client, news, server_focus):
    headers = await register(client)
    await set_focus(client, headers, None, "Экспорт стали и металлургия")

    result = await search_as(await user_id_of(client, headers), "что нового")

    assert result["results"][0]["id"] == news["steel"]


async def test_by_default_search_covers_all_news_and_leaves_focus_to_assistant(client, news):
    headers = await register(client)
    await set_focus(client, headers, "energy", "Поставки газа")

    result = await search_as(await user_id_of(client, headers), "новости", limit=10)

    assert {item["id"] for item in result["results"]} == {news["gas"], news["rate"], news["steel"]}
    assert result["focus"] == {"industry": "Энергетика", "task": "Поставки газа"}
    assert "отбирай и сортируй по нему сам" in result["note"]
    gas = next(item for item in result["results"] if item["id"] == news["gas"])
    assert gas["industries"] == ["Нефть и газ", "Энергетика"]  # по ним ассистент сверяет статью с фокусом


async def test_summary_with_issues_is_hidden_in_search_but_kept_in_article(client, db):
    headers = await register(client)
    source_id = await add_source(db)
    news_id = await add_news(db, source_id, "Газ подорожал", ["energy"], summary_check="issues",
                             summary_issues=["В статье нет цифры 10%"])
    user_id = await user_id_of(client, headers)

    item = (await search_as(user_id, "газ"))["results"][0]
    reset = mcp_server.current_user_id.set(user_id)
    try:
        article = await mcp_server.get_news_article(id=news_id)
    finally:
        mcp_server.current_user_id.reset(reset)

    assert item["summary"] is None and item["summary_check"] == "issues"
    assert article["summary"] == "Выжимка: Газ подорожал"
    assert article["summary_issues"] == ["В статье нет цифры 10%"]


async def test_important_news_high_first_and_today_by_default(client, db):
    headers = await register(client)
    source_id = await add_source(db, "Банк России", trust="official")
    high = await add_news(db, source_id, "Решение по ставке", ["finance"], days_ago=0.01, priority="high")
    medium = await add_news(db, source_id, "Курс рубля", ["finance"], days_ago=0.02, priority="medium")
    await add_news(db, source_id, "Мелкая новость", ["other"], days_ago=0.01, priority="low")
    old_high = await add_news(db, source_id, "Старое решение", ["finance"], days_ago=3, priority="high")
    user_id = await user_id_of(client, headers)

    today = await important_as(user_id)
    with_medium = await important_as(user_id, include_medium=True)
    week = await important_as(user_id, date_from=date.today() - timedelta(days=7))

    assert [item["id"] for item in today["results"]] == [high]
    assert today["results"][0]["source_trust"] == "официальный источник"
    assert today["results"][0]["priority_reasons"] == ["Причина: Решение по ставке"]
    assert [item["id"] for item in with_medium["results"]] == [high, medium]
    assert [item["id"] for item in week["results"]] == [high, old_high]


async def test_no_focus_searches_all_industries_and_says_so(client, news):
    headers = await register(client)

    result = await search_as(await user_id_of(client, headers), "новости", limit=10)

    assert {item["id"] for item in result["results"]} == {news["gas"], news["rate"], news["steel"]}
    assert result["focus"] == {"industry": None, "task": None}
    assert "Фокус пользователя не задан" in result["note"]


async def test_limit_is_respected(client, news):
    headers = await register(client)

    result = await search_as(await user_id_of(client, headers), "новости", limit=1)

    assert len(result["results"]) == 1


async def test_wrong_period_is_a_tool_error(client):
    headers = await register(client)

    with pytest.raises(ToolError, match="позже конца"):
        await search_as(await user_id_of(client, headers), "газ", date_from=date(2026, 10, 20), date_to=date(2026, 10, 1))


async def test_embedder_down_is_a_tool_error(client, fake_embeddings):
    headers = await register(client)
    fake_embeddings.fail = True

    with pytest.raises(ToolError, match="временно недоступен"):
        await search_as(await user_id_of(client, headers), "газ")


# ---------- get_news_article ----------


async def test_get_article_full_text(client, db, news):
    headers = await register(client)
    reset = mcp_server.current_user_id.set(await user_id_of(client, headers))
    try:
        article = await mcp_server.get_news_article(id=news["gas"])
        with pytest.raises(ToolError, match="нет"):
            await mcp_server.get_news_article(id=999999)
    finally:
        mcp_server.current_user_id.reset(reset)

    assert article["title"] == "Поставки газа в Европу снизились"
    assert article["content"].startswith("Поставки газа")
    assert sorted(article["industries"]) == ["Нефть и газ", "Энергетика"]
    assert article["truncated"] is False


# ---------- Протокол MCP через HTTP ----------


async def test_mcp_over_http(client, news):
    """tools/list и tools/call через /mcp — как это делает настоящий клиент."""
    headers = await register(client)
    await set_focus(client, headers, "energy", "Поставки газа")
    key = await create_token(client, headers)
    auth = {**MCP_HEADERS, "Authorization": f"Bearer {key['token']}"}

    # Менеджер транспорта в приложении запускает lifespan; в тестах — здесь (run() можно вызвать один раз)
    async with mcp_server.session_manager.run():
        listed = await client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers=auth)
        called = await client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "search_economic_news", "arguments": {"query": "газ", "limit": 3}},
            },
            headers=auth,
        )

    assert listed.status_code == 200, listed.text
    tools = {tool["name"]: tool for tool in listed.json()["result"]["tools"]}
    assert set(tools) == {"search_economic_news", "get_important_news", "get_news_article"}
    assert "query" in tools["search_economic_news"]["inputSchema"]["required"]
    assert len(tools["search_economic_news"]["description"]) > 200  # подробное описание для модели

    assert called.status_code == 200, called.text
    result = called.json()["result"]
    assert result.get("isError") is not True
    assert result["structuredContent"]["results"][0]["id"] == news["gas"]

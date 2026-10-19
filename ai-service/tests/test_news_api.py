"""Интеграционные тесты эндпоинта приёма новостей."""

from __future__ import annotations

from tests.conftest import make_news


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readyz(client):
    response = client.get("/readyz")
    assert response.status_code == 200
    assert response.json()["status"] == "ready"


def test_ingest_single_news(client):
    response = client.post("/api/v1/news", json=[make_news("n1")])
    assert response.status_code == 200
    body = response.json()
    assert body["accepted"] == 1
    assert body["created"] == 1
    assert body["failed"] == 0
    assert body["results"][0]["status"] == "created"
    assert body["results"][0]["chunks"] == 1


def test_ingest_is_idempotent_by_external_id(client):
    client.post("/api/v1/news", json=[make_news("n1")])
    response = client.post("/api/v1/news", json=[make_news("n1")])
    body = response.json()
    assert body["results"][0]["status"] == "updated"

    listing = client.get("/api/v1/news").json()
    assert listing["total"] == 1


def test_ingest_batch(client):
    items = [make_news(f"n{i}") for i in range(5)]
    response = client.post("/api/v1/news", json=items)
    body = response.json()
    assert body["accepted"] == 5
    assert body["created"] == 5


def test_ingest_rejects_empty_batch(client):
    response = client.post("/api/v1/news", json=[])
    assert response.status_code == 422


def test_ingest_rejects_invalid_item(client):
    bad = make_news("n1")
    bad["url"] = "ftp://не-поддерживается"
    response = client.post("/api/v1/news", json=[bad])
    assert response.status_code == 422


def test_ingest_rejects_too_many_items(client):
    items = [make_news(f"n{i}") for i in range(101)]
    response = client.post("/api/v1/news", json=items)
    assert response.status_code == 422


def test_list_news_with_filters(client):
    client.post(
        "/api/v1/news",
        json=[
            make_news("n1", source="ТАСС", type="news"),
            make_news("n2", source="РБК", type="tender"),
        ],
    )

    all_items = client.get("/api/v1/news").json()
    assert all_items["total"] == 2

    by_source = client.get("/api/v1/news", params={"source": "РБК"}).json()
    assert by_source["total"] == 1
    assert by_source["items"][0]["external_id"] == "n2"

    by_type = client.get("/api/v1/news", params={"type": "tender"}).json()
    assert by_type["total"] == 1

    by_topic = client.get("/api/v1/news", params={"topic": "Машиностроение"}).json()
    assert by_topic["total"] == 2


def test_delete_news(client):
    client.post("/api/v1/news", json=[make_news("n1")])
    response = client.delete("/api/v1/news/n1")
    assert response.status_code == 200
    assert response.json()["deleted_chunks"] == 1

    assert client.get("/api/v1/news").json()["total"] == 0
    assert client.delete("/api/v1/news/n1").status_code == 404

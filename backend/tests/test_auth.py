import hashlib

from sqlalchemy import text

from tests.helpers import PASSWORD, register


async def test_register_returns_token_and_user(client):
    response = await client.post("/api/auth/register", json={"email": "Ann@Example.ru", "password": PASSWORD})

    assert response.status_code == 201
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 7 * 24 * 3600
    assert body["access_token"]
    assert body["user"]["email"] == "ann@example.ru"  # почта приводится к нижнему регистру
    assert set(body["user"]) == {"id", "email", "created_at", "is_admin"}  # хеша пароля в ответе нет


async def test_password_stored_as_argon2_hash(client, db):
    await register(client, "hash@example.ru")

    stored = await db.scalar(text("SELECT password_hash FROM users WHERE email = 'hash@example.ru'"))

    assert stored.startswith("$argon2")
    assert PASSWORD not in stored


async def test_legacy_scrypt_password_works_and_is_rehashed(client, db):
    # так хранил пароли тестовый стенд (ветка live-demo): scrypt$соль$хеш
    salt = bytes(range(16))
    digest = hashlib.scrypt(PASSWORD.encode(), salt=salt, n=2**14, r=8, p=1)
    await db.execute(
        text("INSERT INTO users (email, password_hash) VALUES ('old@example.ru', :hash)"),
        {"hash": f"scrypt${salt.hex()}${digest.hex()}"},
    )
    await db.commit()

    wrong = await client.post("/api/auth/login", json={"email": "old@example.ru", "password": "wrong-password"})
    first = await client.post("/api/auth/login", json={"email": "old@example.ru", "password": PASSWORD})
    stored = await db.scalar(text("SELECT password_hash FROM users WHERE email = 'old@example.ru'"))
    second = await client.post("/api/auth/login", json={"email": "old@example.ru", "password": PASSWORD})

    assert wrong.status_code == 401
    assert first.status_code == 200
    assert stored.startswith("$argon2")  # при входе хеш заменился на Argon2
    assert second.status_code == 200


async def test_register_same_email_any_case_is_conflict(client):
    await register(client, "dup@example.ru")

    response = await client.post("/api/auth/register", json={"email": " DUP@example.ru ", "password": PASSWORD})

    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "email_taken"
    assert error["field"] == "email"
    assert error["message"].startswith("Эта почта уже зарегистрирована")


async def test_register_short_password(client):
    response = await client.post("/api/auth/register", json={"email": "a@example.ru", "password": "123"})

    assert response.status_code == 422
    assert response.json()["error"] == {
        "code": "validation_error",
        "message": "Пароль должен быть не короче 8 символов.",
        "field": "password",
    }


async def test_register_invalid_email(client):
    response = await client.post("/api/auth/register", json={"email": "not-an-email", "password": PASSWORD})

    assert response.status_code == 422
    assert response.json()["error"]["field"] == "email"


async def test_register_without_body(client):
    response = await client.post("/api/auth/register")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


async def test_login_success(client):
    await register(client, "login@example.ru")

    response = await client.post("/api/auth/login", json={"email": "LOGIN@example.ru", "password": PASSWORD})

    assert response.status_code == 200
    assert response.json()["user"]["email"] == "login@example.ru"


async def test_login_wrong_password_and_unknown_email_look_the_same(client):
    await register(client, "login@example.ru")

    wrong_password = await client.post("/api/auth/login", json={"email": "login@example.ru", "password": "wrongpass1"})
    unknown_email = await client.post("/api/auth/login", json={"email": "nobody@example.ru", "password": PASSWORD})

    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json()
    assert wrong_password.json()["error"]["code"] == "invalid_credentials"


async def test_me_with_token(client):
    headers = await register(client, "me@example.ru")

    response = await client.get("/api/me", headers=headers)

    assert response.status_code == 200
    assert response.json()["email"] == "me@example.ru"


async def test_me_without_token(client):
    response = await client.get("/api/me")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"
    assert response.headers["www-authenticate"] == "Bearer"


async def test_me_with_broken_token(client):
    response = await client.get("/api/me", headers={"Authorization": "Bearer not.a.jwt"})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"

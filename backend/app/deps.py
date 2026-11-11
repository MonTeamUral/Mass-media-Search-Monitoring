"""Кто делает запрос.

В REST API пускают два вида токенов в заголовке Authorization: Bearer:
- вход кабинета (JWT из /api/auth/login);
- ключ доступа из /api/tokens (msmm_...), тот же, что для MCP. По нему работают внешние клиенты API,
  например Telegram-бот (#31): от имени пользователя, с его регионом и скрытыми источниками.
Ключами доступа нельзя управлять ключами: /api/tokens – только после входа в кабинет (CabinetUser).
"""

from datetime import timedelta
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import DbSession
from app.config import settings
from app.errors import ForbiddenError, UnauthorizedError
from app.models import ApiToken, User
from app.security import API_TOKEN_PREFIX, decode_access_token, hash_api_token

bearer_scheme = HTTPBearer(auto_error=False, scheme_name="bearerAuth", bearerFormat="JWT")


async def user_id_by_api_token(db: AsyncSession, token: str) -> int | None:
    """id пользователя по ключу доступа или None, если ключа нет в базе или он отозван."""
    row = (
        await db.execute(
            select(ApiToken.id, ApiToken.user_id).where(
                ApiToken.token_hash == hash_api_token(token),
                ApiToken.revoked_at.is_(None),
            )
        )
    ).first()
    if row is None:
        return None
    # Когда ключом пользовались – видно в кабинете. Пишем не чаще раза в минуту, чтобы не нагружать базу
    await db.execute(
        update(ApiToken)
        .where(
            ApiToken.id == row.id,
            or_(ApiToken.last_used_at.is_(None), ApiToken.last_used_at < func.now() - timedelta(minutes=1)),
        )
        .values(last_used_at=func.now())
    )
    await db.commit()
    return row.user_id


async def user_by_token(db: AsyncSession, token: str, api_keys: bool = True) -> User | None:
    if token.startswith(API_TOKEN_PREFIX):
        user_id = await user_id_by_api_token(db, token) if api_keys else None
    else:
        user_id = decode_access_token(token)
    return await db.get(User, user_id) if user_id is not None else None


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    db: DbSession,
) -> User:
    user = await user_by_token(db, credentials.credentials) if credentials else None
    if user is None:
        raise UnauthorizedError()
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


async def get_cabinet_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    db: DbSession,
) -> User:
    """Только вход кабинета: ключом доступа нельзя создавать и отзывать ключи."""
    user = await user_by_token(db, credentials.credentials, api_keys=False) if credentials else None
    if user is None:
        raise UnauthorizedError()
    return user


CabinetUser = Annotated[User, Depends(get_cabinet_user)]


async def get_optional_user(request: Request, db: DbSession) -> User | None:
    """Пользователь, если прислан верный токен или ключ, иначе None: для экранов, открытых без входа.

    Заголовок читается напрямую, а не через bearer_scheme: так эндпоинт остается в OpenAPI открытым без токена.
    """
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return None
    return await user_by_token(db, token.strip())


OptionalUser = Annotated[User | None, Depends(get_optional_user)]


def is_admin(user: User) -> bool:
    """Администратор – почта из ADMIN_EMAILS (через запятую, без учета регистра)."""
    admins = {email.strip().lower() for email in settings.admin_emails.split(",") if email.strip()}
    return user.email.lower() in admins


async def get_admin_user(user: CurrentUser) -> User:
    if not is_admin(user):
        raise ForbiddenError()
    return user


AdminUser = Annotated[User, Depends(get_admin_user)]

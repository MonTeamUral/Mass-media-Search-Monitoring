from fastapi import APIRouter, Response, status
from sqlalchemy import func, select, update

from app.db import DbSession
from app.deps import CabinetUser
from app.errors import NotFoundError, responses
from app.models import ApiToken
from app.schemas import ApiTokenCreated, TokenCreate
from app import schemas
from app.security import generate_api_token, hash_api_token

router = APIRouter(prefix="/api", tags=["tokens"])


@router.get(
    "/tokens",
    response_model=list[schemas.ApiToken],
    summary="Ключи доступа пользователя",
    description="Только действующие ключи, новые сверху. Сам ключ не возвращается — он показывается один раз при создании.",
    responses=responses(401),
)
async def list_tokens(user: CabinetUser, db: DbSession):
    stmt = (
        select(ApiToken)
        .where(ApiToken.user_id == user.id, ApiToken.revoked_at.is_(None))  # свои и действующие
        .order_by(ApiToken.created_at.desc(), ApiToken.id.desc())  # новые сверху
    )
    return (await db.scalars(stmt)).all()


@router.post(
    "/tokens",
    response_model=ApiTokenCreated,
    status_code=status.HTTP_201_CREATED,
    summary="Создать ключ доступа",
    description="Возвращает ключ целиком один раз. В базе хранится только его хеш.",
    responses=responses(401, 422),
)
async def create_token(data: TokenCreate, user: CabinetUser, db: DbSession):
    token = generate_api_token()
    row = ApiToken(user_id=user.id, name=data.name, token_hash=hash_api_token(token))
    db.add(row)
    await db.commit()
    await db.refresh(row)  # id и created_at выставила база
    # Ключ целиком есть только здесь: в базе хеш, из него ключ не восстановить
    return ApiTokenCreated(
        id=row.id,
        name=row.name,
        created_at=row.created_at,
        last_used_at=row.last_used_at,
        token=token,
    )


@router.delete(
    "/tokens/{id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Отозвать ключ",
    description="Ключ перестаёт работать сразу. Строка в базе остаётся с заполненным `revoked_at`.",
    responses=responses(401, 404, 422),
)
async def revoke_token(id: int, user: CabinetUser, db: DbSession):  # имя id — как в контракте
    # Один UPDATE: чужой (user_id) и уже отозванный (revoked_at IS NULL) ключ не затронет.
    # RETURNING id покажет, изменилась ли строка.
    result = await db.execute(
        update(ApiToken)
        .where(ApiToken.id == id, ApiToken.user_id == user.id, ApiToken.revoked_at.is_(None))
        .values(revoked_at=func.now())
        .returning(ApiToken.id)
    )
    if result.scalar_one_or_none() is None:
        # одинаковый ответ для чужого, несуществующего и уже отозванного ключа
        raise NotFoundError("Ключ не найден: возможно, его уже отозвали. Обновите страницу.")
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)

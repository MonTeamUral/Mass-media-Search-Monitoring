from fastapi import APIRouter, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.config import settings
from app.db import DbSession
from app.deps import CurrentUser
from app.errors import EmailTakenError, InvalidCredentialsError, responses
from app.models import User
from app.schemas import AuthResponse, Credentials
from app import schemas
from app.security import create_access_token, hash_password, is_legacy_hash, verify_password

router = APIRouter(prefix="/api", tags=["auth"])


def build_auth_response(user: User) -> AuthResponse:
    return AuthResponse(
        access_token=create_access_token(user.id),
        expires_in=settings.jwt_expires_seconds,
        user=schemas.User.model_validate(user),
    )


@router.post(
    "/auth/register",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Регистрация",
    responses=responses(409, 422),
)
async def register(data: Credentials, db: DbSession):
    exists = await db.scalar(select(User.id).where(func.lower(User.email) == data.email))
    if exists is not None:
        raise EmailTakenError()

    user = User(email=data.email, password_hash=await hash_password(data.password))
    db.add(user)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise EmailTakenError()
    await db.refresh(user)
    return build_auth_response(user)


@router.post("/auth/login", response_model=AuthResponse, summary="Вход", responses=responses(401, 422))
async def login(data: Credentials, db: DbSession):
    user = await db.scalar(select(User).where(func.lower(User.email) == data.email))
    if user is None or not await verify_password(data.password, user.password_hash):
        raise InvalidCredentialsError()
    if is_legacy_hash(user.password_hash):
        user.password_hash = await hash_password(data.password)
        await db.commit()
    return build_auth_response(user)


@router.get("/me", response_model=schemas.User, summary="Текущий пользователь", responses=responses(401))
async def get_me(user: CurrentUser):
    return user
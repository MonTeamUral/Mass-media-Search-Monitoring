import hmac

from fastapi import APIRouter, Request, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.config import settings
from app.db import DbSession
from app.deps import CurrentUser, is_admin
from app.errors import EmailTakenError, InvalidCredentialsError, InviteRequiredError, responses
from app.models import User
from app.schemas import AuthResponse, Credentials, Registration, RegistrationInfo
from app import schemas
from app.security import create_access_token, hash_password, is_legacy_hash, verify_password

router = APIRouter(prefix="/api", tags=["auth"])


def user_out(user: User) -> schemas.User:
    return schemas.User(id=user.id, email=user.email, created_at=user.created_at, is_admin=is_admin(user))


def build_auth_response(user: User, request: Request | None = None) -> AuthResponse:
    if request is not None:
        # журнал действий: вход и регистрация – уже от имени пользователя
        request.state.user_id = user.id
    return AuthResponse(
        access_token=create_access_token(user.id),
        expires_in=settings.jwt_expires_seconds,
        user=user_out(user),
    )


@router.get(
    "/auth/registration",
    response_model=RegistrationInfo,
    summary="Как устроена регистрация",
    description="Нужен ли код приглашения: кабинет показывает поле для него на странице регистрации.",
)
async def registration_info():
    return RegistrationInfo(invite_required=bool(settings.registration_code.strip()))


@router.post(
    "/auth/register",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Регистрация",
    description="Если задан код приглашения (REGISTRATION_CODE), без него или с неверным кодом – 403 invite_required.",
    responses=responses(403, 409, 422),
)
async def register(data: Registration, db: DbSession, request: Request):
    code = settings.registration_code.strip()
    # сравнение за одинаковое время: по скорости ответа код не подобрать
    if code and not hmac.compare_digest((data.invite_code or "").strip().encode(), code.encode()):
        raise InviteRequiredError()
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
    return build_auth_response(user, request)


@router.post("/auth/login", response_model=AuthResponse, summary="Вход", responses=responses(401, 422))
async def login(data: Credentials, db: DbSession, request: Request):
    user = await db.scalar(select(User).where(func.lower(User.email) == data.email))
    if user is None or not await verify_password(data.password, user.password_hash):
        # журнал действий: неудачный вход – с какой почты пытались войти
        request.state.event = {"email": data.email}
        raise InvalidCredentialsError()
    if is_legacy_hash(user.password_hash):
        user.password_hash = await hash_password(data.password)
        await db.commit()
    return build_auth_response(user, request)


@router.get("/me", response_model=schemas.User, summary="Текущий пользователь", responses=responses(401))
async def get_me(user: CurrentUser):
    return user_out(user)
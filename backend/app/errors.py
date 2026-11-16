import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.schemas import Error

logger = logging.getLogger(__name__)


class AppError(Exception):
    status_code = 400
    code = "validation_error"
    default_message = "Проверьте данные и попробуйте ещё раз."
    default_field: str | None = None
    headers: dict[str, str] | None = None

    def __init__(self, message: str | None = None, field: str | None = None):
        self.message = message or self.default_message
        self.field = field or self.default_field
        super().__init__(self.message)


class UnauthorizedError(AppError):
    status_code = 401
    code = "unauthorized"
    default_message = "Сеанс истёк. Войдите снова."
    headers = {"WWW-Authenticate": "Bearer"}


class ForbiddenError(AppError):
    status_code = 403
    code = "forbidden"
    default_message = "Этот раздел только для администратора."


class InviteRequiredError(AppError):
    status_code = 403
    code = "invite_required"
    default_message = "Регистрация по приглашению: введите код, который выдал администратор."
    default_field = "invite_code"


class TooManyRequestsError(AppError):
    status_code = 429
    code = "too_many_requests"
    default_message = "Слишком много вопросов подряд. Попробуйте немного позже."

    def __init__(self, message: str | None = None, retry_after: int | None = None):
        super().__init__(message)
        if retry_after:
            self.headers = {"Retry-After": str(retry_after)}


class InvalidCredentialsError(AppError):
    status_code = 401
    code = "invalid_credentials"
    default_message = "Неверная почта или пароль. Проверьте раскладку и попробуйте ещё раз."


class EmailTakenError(AppError):
    status_code = 409
    code = "email_taken"
    default_message = "Эта почта уже зарегистрирована. Войдите с ней или укажите другую."
    default_field = "email"


class UnknownIndustryError(AppError):
    status_code = 422
    code = "unknown_industry"
    default_message = "Такой отрасли нет в списке. Обновите страницу и выберите отрасль заново."
    default_field = "industry_code"


class UnknownRegionError(AppError):
    status_code = 422
    code = "unknown_region"
    default_message = "Такого региона нет в списке. Обновите страницу и выберите регион заново."
    default_field = "region_code"


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"
    default_message = "Не найдено."


class InvalidPeriodError(AppError):
    status_code = 422
    code = "validation_error"
    default_message = "Начало периода позже конца. Поменяйте даты местами."
    default_field = "date_from"


class NothingToDeleteError(AppError):
    status_code = 422
    code = "validation_error"
    default_message = "Выберите, какие записи удалить: пользователя, слова или другой отбор."


class ModelLimitError(AppError):
    status_code = 503
    code = "model_limit"
    default_message = "Дневной лимит обращений к ИИ исчерпан. Попробуйте позже."


class EmbedderUnavailableError(AppError):
    status_code = 503
    code = "embedder_unavailable"
    default_message = "Поиск по смыслу сейчас недоступен. Попробуйте через минуту."


class StorageUnavailableError(AppError):
    status_code = 503
    code = "storage_unavailable"
    default_message = "Хранилище страниц не отвечает. Попробуйте через минуту."


def error_response(
        status_code: int,
        code: str,
        message: str,
        field: str | None = None,
        headers: dict[str, str] | None = None,
) -> JSONResponse:
    error = {"code": code, "message": message}
    if field:
        error["field"] = field
    return JSONResponse({"error": error}, status_code=status_code, headers=headers)


def responses(*status_codes: int) -> dict:
    """Описание ошибок для OpenAPI: responses=responses(401, 404) — в /docs появится схема Error."""
    return {code: {"model": Error} for code in status_codes}


FIELD_MESSAGES = {
    "email": "Проверьте адрес почты: в нём должны быть @ и домен.",
    "task_text": "Задача слишком длинная: не больше 2000 символов.",
    "name": "Назовите ключ: от 1 до 100 символов, например «Рабочий ноутбук».",
    "industry_code": "Выберите отрасль из списка или оставьте поле пустым.",
    "messages": "Последнее сообщение должно быть вопросом.",
    "messages.content": "Сообщение слишком длинное: не больше 8000 символов.",
    "q": "Напишите, что искать: от 1 до 2000 символов.",
}


def validation_message(field: str | None, error_type: str) -> str:
    if field == "password":
        if error_type == "string_too_long":
            return "Пароль должен быть не длиннее 128 символов."
        return "Пароль должен быть не короче 8 символов."
    if field in FIELD_MESSAGES:
        return FIELD_MESSAGES[field]
    if error_type == "json_invalid":
        return "Не удалось прочитать запрос: тело должно быть корректным JSON."
    if field is None:
        return "Запрос не заполнен: отправьте данные в формате JSON."
    return f"Проверьте значение поля «{field}»."


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        return error_response(exc.status_code, exc.code, exc.message, exc.field, exc.headers)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        first = exc.errors()[0]
        names = [str(part) for part in first["loc"][1:] if not isinstance(part, int)]
        field = ".".join(names) or None
        return error_response(422, "validation_error", validation_message(field, first["type"]), field)

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        if exc.status_code == 404:
            return error_response(404, "not_found", "Такого адреса нет в API.")
        if exc.status_code == 405:
            return error_response(405, "not_found", "Этот метод для адреса не поддерживается.")
        return error_response(exc.status_code, "validation_error", str(exc.detail))

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Необработанная ошибка: %s %s", request.method, request.url.path)
        return error_response(500, "internal_error", "Что-то пошло не так на сервере. Попробуйте позже.")
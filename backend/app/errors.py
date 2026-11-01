from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class ApiError(Exception):
    """Ошибка в формате контракта: машинный code и message для человека."""

    def __init__(self, status: int, code: str, message: str, field: str | None = None) -> None:
        self.status = status
        self.code = code
        self.message = message
        self.field = field


def unauthorized() -> ApiError:
    return ApiError(401, "unauthorized", "Сеанс истёк. Войдите снова.")


def not_found(message: str) -> ApiError:
    return ApiError(404, "not_found", message)


async def api_error_handler(_: Request, exc: ApiError) -> JSONResponse:
    error = {"code": exc.code, "message": exc.message}
    if exc.field:
        error["field"] = exc.field
    return JSONResponse({"error": error}, status_code=exc.status)


async def validation_error_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    first = exc.errors()[0] if exc.errors() else {}
    field = next((str(part) for part in reversed(first.get("loc", [])) if isinstance(part, str)), None)
    return JSONResponse(
        {"error": {"code": "validation_error", "message": "Проверьте заполнение формы.", "field": field}},
        status_code=422,
    )

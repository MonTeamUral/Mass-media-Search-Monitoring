"""Pydantic-схемы запросов и ответов.

Имена классов совпадают с components/schemas в contracts/openapi.yaml: FastAPI берёт имя класса
как имя схемы в /api/openapi.json, а фронт генерирует типы по этим именам.
ORM-модели с такими же именами (Industry, User, ApiToken) импортируются в роутерах как models.X.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from pydantic.json_schema import SkipJsonSchema

# --- auth ---


class Credentials(BaseModel):
    # maxLength из контракта только для документации: длину почты (до 254) проверяет сам EmailStr
    email: EmailStr = Field(json_schema_extra={"maxLength": 254})
    password: str = Field(min_length=8, max_length=128)

    @field_validator("email", mode="before")
    @classmethod
    def strip_email(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("email")
    @classmethod
    def lower_email(cls, value: str) -> str:
        return value.lower()


class User(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    created_at: datetime


class AuthResponse(BaseModel):
    # поле со значением по умолчанию в ответе всё равно есть всегда — в схеме отмечаем его обязательным
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    access_token: str = Field(description="JWT для заголовка Authorization")
    token_type: Literal["bearer"] = "bearer"
    expires_in: int = Field(description="Через сколько секунд токен истечёт", examples=[604800])
    user: User


# --- focus ---


class Industry(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    code: str = Field(examples=["energy"])
    name: str = Field(examples=["Энергетика"])


class Focus(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    # обязательные поля, которые могут быть null: без значения по умолчанию
    industry_code: str | None = Field(examples=["energy"])
    task_text: str = Field(examples=["Анализ рисков Газпрома по поставкам газа в Европу"])
    updated_at: datetime | None


class FocusUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    industry_code: str | None = Field(description="Код из /api/industries или null, чтобы снять отрасль")
    task_text: str = Field(max_length=2000)


# --- tokens ---


class TokenCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=100)


class ApiToken(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str = Field(examples=["Рабочий ноутбук"])
    created_at: datetime
    last_used_at: datetime | None = Field(
        description="Когда ассистент последний раз подключался с этим ключом; null — ещё ни разу"
    )


class ApiTokenCreated(ApiToken):
    token: str = Field(
        description="Ключ целиком. Показывается один раз, потом его не получить.",
        examples=["msmm_3f9c2a7e5b1d4c8f9a0b6e2d7c1f4a3b"],
    )


# --- system ---


class Health(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    status: Literal["ok"] = "ok"


class NewsByStatus(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    new: int = Field(0, description="Ждут обработки")
    processing: int = 0
    indexed: int = Field(0, description="Готовы к поиску")
    skipped: int = Field(0, description="Пустые или слишком короткие")
    failed: int = Field(0, description="Не удалось обработать")


class Stats(BaseModel):
    news_total: int = Field(description="Всего новостей в базе")
    news_by_status: NewsByStatus
    sources_enabled: int = Field(description="Сколько источников включено")
    last_collected_at: datetime | None = Field(description="Когда collector последний раз нашёл новость")
    last_indexed_at: datetime | None = Field(description="Когда ai-worker последний раз обработал новость")


# --- ошибки (только для документации: ответ собирает app/errors.py) ---

ErrorCode = Literal[
    "validation_error", "email_taken", "invalid_credentials", "unauthorized", "not_found", "unknown_industry"
]


class ErrorBody(BaseModel):
    code: ErrorCode
    message: str = Field(
        description="Текст для человека, на русском",
        examples=["Неверная почта или пароль. Проверьте раскладку и попробуйте ещё раз."],
    )
    # необязательная строка: в схеме без null, в ответе поле просто отсутствует
    field: str | SkipJsonSchema[None] = Field(None, description="Поле запроса, к которому относится ошибка")


class Error(BaseModel):
    error: ErrorBody

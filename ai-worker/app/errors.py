"""Виды ошибок внешних сервисов. От вида зависит, повторять запрос или нет."""


class TransientError(Exception):
    """Временный сбой (429, 5xx, таймаут, обрыв связи): запрос можно повторить.

    status – HTTP-код ответа модели, None – ответа не было (таймаут, обрыв связи).
    """

    def __init__(self, message: str, retry_after: float = 0.0, status: int | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after
        self.status = status


class PermanentError(Exception):
    """Ошибка, которую повтор не исправит (400, 403, 413 и подобные)."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class BadResponseError(Exception):
    """Модель ответила не по схеме: повторяется один раз."""


class AuthError(Exception):
    """Неверный ключ GigaChat (401): обработка останавливается, попытки не тратятся."""


class ModelPaused(Exception):
    """Обращения к модели приостановлены (app/gate.py): шлюз ограничил запросы, отказал в доступе
    или исчерпан дневной лимит. Статья сохраняется без выжимки, догонялка разметит ее после паузы."""

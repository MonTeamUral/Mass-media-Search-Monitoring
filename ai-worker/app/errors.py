"""Виды ошибок внешних сервисов. От вида зависит, повторять запрос или нет."""


class TransientError(Exception):
    """Временный сбой (429, 5xx, таймаут, обрыв связи): запрос можно повторить."""

    def __init__(self, message: str, retry_after: float = 0.0) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class PermanentError(Exception):
    """Ошибка, которую повтор не исправит (400, 413 и подобные)."""


class BadResponseError(Exception):
    """Модель ответила не по схеме: повторяется один раз."""


class AuthError(Exception):
    """Неверный ключ GigaChat (401): обработка останавливается, попытки не тратятся."""

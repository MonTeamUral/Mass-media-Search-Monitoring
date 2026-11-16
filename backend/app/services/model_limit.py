"""Лимиты шлюза модели (LiteLLM): исчерпан дневной бюджет расходов или слишком частые запросы.

Шлюз отвечает 422 budget_exceeded, когда команда потратила дневной бюджет, и 429 на частые запросы.
Пользователю вместо «модель ответила ошибкой 422» – что случилось и когда заработает.
"""

BUDGET_MESSAGE = (
    "Дневной лимит обращений к ИИ исчерпан. ИИ-ассистент, поиск по смыслу и выводы ИИ заработают после его "
    "обновления, обычно в течение суток. Остальные разделы работают."
)
RATE_MESSAGE = "Слишком много обращений к ИИ подряд. Попробуйте через минуту."


def limit_message(status: int, text: str) -> str | None:
    """Сообщение для пользователя, если ответ шлюза – лимит; иначе None."""
    if 400 <= status < 500 and "budget" in text.lower():
        return BUDGET_MESSAGE
    if status == 429:
        return RATE_MESSAGE
    return None


class ModelLimitReached(Exception):
    """Шлюз модели отказал по лимиту; message – что сказать пользователю."""

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)

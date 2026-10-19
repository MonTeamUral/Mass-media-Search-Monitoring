"""Разбиение текста на чанки для эмбеддингов.

Embeddings-2 имеет контекст 512 токенов (~3500 символов русского текста),
поэтому длинные новости режутся по абзацам с перекрытием. Заголовок
приклеивается к каждому чанку перед эмбеддингом — так retrieval находит
новость и по теме заголовка.
"""

from __future__ import annotations


def chunk_text(
    title: str,
    content: str,
    *,
    max_chars: int = 3500,
    overlap_chars: int = 200,
) -> list[str]:
    """Разбить content на чанки <= max_chars символов с перекрытием.

    Короткий текст возвращается одним чанком. Заголовок в чанк не входит —
    он добавляется при подготовке эмбеддинга и хранится отдельно в payload.
    """
    text = content.strip()
    if not text:
        return [title.strip()]
    if len(text) <= max_chars:
        return [text]

    paragraphs = [p.strip() for p in text.split("\n") if p.strip()]
    if not paragraphs:
        paragraphs = [text]

    chunks: list[str] = []
    current = ""

    def _flush() -> None:
        nonlocal current
        if current.strip():
            chunks.append(current.strip())
        current = ""

    for paragraph in paragraphs:
        # абзац длиннее лимита — режем его внахлёст по символам
        if len(paragraph) > max_chars:
            _flush()
            start = 0
            while start < len(paragraph):
                end = min(start + max_chars, len(paragraph))
                chunks.append(paragraph[start:end].strip())
                if end >= len(paragraph):
                    break
                start = end - overlap_chars
            continue

        candidate = f"{current}\n{paragraph}" if current else paragraph
        if len(candidate) <= max_chars:
            current = candidate
        else:
            _flush()
            # перекрытие: начинаем следующий чанк с хвоста предыдущего
            tail = current[-overlap_chars:] if (chunks and overlap_chars) else ""
            current = f"{tail}\n{paragraph}" if tail else paragraph

    _flush()
    return [c for c in chunks if c]


def embedding_text(title: str, chunk: str) -> str:
    """Текст, который отправляется в эмбеддинг-модель."""
    return f"{title}\n{chunk}"


def context_text(title: str, chunk: str, max_chars: int) -> str:
    """Текст чанка для контекста LLM (заголовок + обрезанный текст)."""
    if len(chunk) <= max_chars:
        return chunk
    return chunk[:max_chars].rstrip() + "…"

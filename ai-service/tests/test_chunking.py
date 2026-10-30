"""Тесты чанкинг-логики."""

from app.services.chunking import chunk_text, context_text, embedding_text


def test_short_text_single_chunk():
    chunks = chunk_text("Заголовок", "Короткий текст.")
    assert chunks == ["Короткий текст."]


def test_long_text_split_into_multiple_chunks():
    paragraph = "Абзац номер {i}. " + "Текст новости. " * 30
    content = "\n".join(paragraph.format(i=i) for i in range(20))
    chunks = chunk_text("Заголовок", content, max_chars=1000, overlap_chars=100)

    assert len(chunks) > 1
    assert all(len(chunk) <= 1000 for chunk in chunks)
    # содержание не теряется: первая и последняя часть текста присутствуют
    assert "Абзац номер 0." in chunks[0]
    assert "Абзац номер 19." in chunks[-1]


def test_very_long_paragraph_hard_split():
    chunks = chunk_text("З", "x" * 2500, max_chars=1000, overlap_chars=100)
    assert len(chunks) >= 3
    assert all(len(chunk) <= 1000 for chunk in chunks)


def test_embedding_text_includes_title():
    assert embedding_text("Заголовок", "текст") == "Заголовок\nтекст"


def test_context_text_truncates_with_ellipsis():
    assert context_text("З", "a" * 100, max_chars=50) == "a" * 50 + "…"
    assert context_text("З", "короткий", max_chars=50) == "короткий"

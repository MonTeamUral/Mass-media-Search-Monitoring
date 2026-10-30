"""Тесты утилит: инлайн JSON-схемы, чанкинг покрыт в test_chunking."""

from app.models.summary import SummaryDraft
from app.services.rag import inline_json_schema


def test_inline_json_schema_resolves_refs():
    schema = SummaryDraft.model_json_schema()
    assert "$defs" in schema, "pydantic должен был сгенерировать $defs для вложенной модели"

    inlined = inline_json_schema(schema)

    assert "$defs" not in inlined
    assert "$ref" not in str(inlined)
    # вложенная точка сохраняет свойства
    points_items = inlined["properties"]["points"]["items"]
    assert set(points_items["properties"]) == {"title", "text", "source_ids"}
    assert inlined["type"] == "object"
    assert "insufficient_data" in inlined["properties"]


def test_inline_json_schema_is_recursive():
    schema = {
        "type": "object",
        "$defs": {
            "A": {"type": "object", "properties": {"b": {"$ref": "#/$defs/B"}}},
            "B": {"type": "string"},
        },
        "properties": {"a": {"$ref": "#/$defs/A"}},
    }
    result = inline_json_schema(schema)
    assert result["properties"]["a"]["properties"]["b"]["type"] == "string"
    assert "$ref" not in str(result)
    assert "$defs" not in result

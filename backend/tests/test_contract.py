"""OpenAPI бэкенда совпадает с contracts/openapi.yaml: фронт генерирует типы из контракта."""

from scripts.check_contract import find_problems, load_contract

# Известное расхождение: FastAPI честно описывает 422 на нечисловой id, в контракте его нет.
# Уберётся, когда 422 допишут в контракт.
KNOWN = {"DELETE /api/tokens/{id}: коды ответов ['204', '401', '404', '422'], в контракте ['204', '401', '404']"}


def test_openapi_matches_contract(app):
    problems = set(find_problems(load_contract(), app.openapi()))

    assert problems - KNOWN == set()

"""Сверка OpenAPI бэкенда с contracts/openapi.yaml.

Запуск из папки backend:  python -m scripts.check_contract
База и embedder для этого не нужны, нужен только backend/.env (его читает app.config).
Код возврата 1, если есть расхождения, — скрипт можно запускать в CI.
"""

import sys
from pathlib import Path

import yaml

from app.main import app

CONTRACT_PATH = Path(__file__).resolve().parents[2] / "contracts" / "openapi.yaml"
HTTP_METHODS = {"get", "post", "put", "patch", "delete"}


def operations(spec: dict) -> dict:
    """{("/api/me", "get"): описание операции, ...}"""
    return {
        (path, method): operation
        for path, item in spec["paths"].items()
        for method, operation in item.items()
        if method in HTTP_METHODS
    }


def is_public(operation: dict, spec: dict) -> bool:
    # security у операции перекрывает общее правило файла; пустой список — открыт без токена
    return operation.get("security", spec.get("security", [])) == []


def schemas_of(spec: dict) -> dict:
    return spec.get("components", {}).get("schemas", {})


def resolve(schema: dict, spec: dict) -> dict:
    """Схема с раскрытыми $ref и allOf: {"properties": {...}, "required": [...]}."""
    if "$ref" in schema:
        return resolve(schemas_of(spec)[schema["$ref"].rsplit("/", 1)[-1]], spec)
    if "allOf" in schema:
        properties, required = {}, []
        for part in schema["allOf"]:
            part = resolve(part, spec)
            properties.update(part.get("properties", {}))
            required += part.get("required", [])
        return {"properties": properties, "required": required}
    return schema


def type_of(prop: dict) -> set[str]:
    """Тип поля без подробностей: {"string", "null"}, {"integer"}, {"object"}…"""
    if "$ref" in prop or "allOf" in prop or "properties" in prop:
        return {"object"}
    if "anyOf" in prop:
        return set().union(*(type_of(option) for option in prop["anyOf"]))
    value = prop.get("type", "any")
    return set(value) if isinstance(value, list) else {value}


def compare_schema(name: str, expected: dict, actual: dict, contract: dict, ours: dict, problems: list) -> None:
    expected, actual = resolve(expected, contract), resolve(actual, ours)
    exp_props, act_props = expected.get("properties", {}), actual.get("properties", {})

    for field in sorted(exp_props.keys() - act_props.keys()):
        problems.append(f"схема {name}: нет поля {field}")
    for field in sorted(act_props.keys() - exp_props.keys()):
        problems.append(f"схема {name}: лишнее поле {field}")
    for field in sorted(exp_props.keys() & act_props.keys()):
        if type_of(exp_props[field]) != type_of(act_props[field]):
            problems.append(
                f"схема {name}.{field}: тип {sorted(type_of(act_props[field]))}, "
                f"в контракте {sorted(type_of(exp_props[field]))}"
            )

    exp_req, act_req = set(expected.get("required", [])), set(actual.get("required", []))
    if exp_req != act_req:
        problems.append(f"схема {name}: обязательные {sorted(act_req)}, в контракте {sorted(exp_req)}")


def load_contract() -> dict:
    return yaml.safe_load(CONTRACT_PATH.read_text(encoding="utf-8"))


def find_problems(contract: dict, ours: dict) -> list[str]:
    """Все расхождения OpenAPI бэкенда (ours) с контрактом; пустой список — всё совпадает."""
    problems: list[str] = []

    # 1. Пути и методы
    expected_ops, actual_ops = operations(contract), operations(ours)
    for path, method in sorted(expected_ops.keys() - actual_ops.keys()):
        problems.append(f"нет эндпоинта: {method.upper()} {path}")
    for path, method in sorted(actual_ops.keys() - expected_ops.keys()):
        problems.append(f"лишний эндпоинт: {method.upper()} {path}")

    # 2. Для каждого эндпоинта: коды ответов и нужен ли токен
    for key in sorted(expected_ops.keys() & actual_ops.keys()):
        path, method = key
        expected, actual = expected_ops[key], actual_ops[key]
        name = f"{method.upper()} {path}"
        expected_codes, actual_codes = set(expected["responses"]), set(actual["responses"])
        if expected_codes != actual_codes:
            problems.append(f"{name}: коды ответов {sorted(actual_codes)}, в контракте {sorted(expected_codes)}")
        if is_public(expected, contract) != is_public(actual, ours):
            need = "без токена" if is_public(expected, contract) else "с токеном"
            problems.append(f"{name}: по контракту должен работать {need}")

    # 3. Схемы с одинаковыми именами: поля, их типы и обязательность
    for name, expected in schemas_of(contract).items():
        actual = schemas_of(ours).get(name)
        if actual is None:
            problems.append(f"схема {name}: нет в нашем OpenAPI")
            continue
        compare_schema(name, expected, actual, contract, ours, problems)

    return problems


def main() -> int:
    problems = find_problems(load_contract(), app.openapi())
    if problems:
        print(f"Расхождения с контрактом ({len(problems)}):")
        for problem in problems:
            print(" -", problem)
        return 1
    print("Расхождений с контрактом не найдено.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

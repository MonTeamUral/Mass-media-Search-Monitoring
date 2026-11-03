"""Приоритет новости для аналитика министерства: баллы за признаки.

Признаки отмечает модель, отвечая «да/нет» на вопросы о новости (llm.py), а надежность источника берется
из sources.trust. Сама модель ставит приоритет плохо: на настоящих статьях она почти всем давала «средний».
На простые вопросы она отвечает надежнее, а итог считается здесь по правилам, которые легко поменять.
На 14 статьях из всех источников так вышло 5 высоких, 5 средних и 4 низких приоритета, 12 из них совпали
с ручной оценкой.
"""

GOVERNMENT = "government"  # решение или инициатива властей, налоговой или Банка России
MACRO = "macro"            # макропоказатели и прогнозы: инфляция, ВВП, ставка, занятость, бюджет
REGION = "region"          # событие в регионе министерства (settings.priority_region) или прямо его касается
SCALE = "scale"            # целая отрасль, системообразующая компания или сотни тысяч людей
PRIVATE = "private"        # мелочь: частная история, советы, реклама, продажа отдельного объекта
OFFICIAL = "official"      # источник – госорган или регулятор (sources.trust)

# признаки, которые отмечает модель
MODEL_FLAGS = (GOVERNMENT, MACRO, REGION, SCALE, PRIVATE)

WEIGHTS = {GOVERNMENT: 2, MACRO: 2, REGION: 2, SCALE: 2, OFFICIAL: 1, PRIVATE: -4}
HIGH_FROM = 4
MEDIUM_FROM = 2


def priority(factors: list[str]) -> str:
    """high, medium или low по сумме баллов признаков."""
    score = sum(WEIGHTS[factor] for factor in factors)
    if score >= HIGH_FROM:
        return "high"
    return "medium" if score >= MEDIUM_FROM else "low"

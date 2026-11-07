"""Отбор ленты «Новости» в чате: как фильтры раздела «События» в кабинете. Хранится в telegram_chats.feed."""

from dataclasses import asdict, dataclass, fields
from datetime import date, timedelta
from typing import Any

PAGE_SIZE = 10

# id – то, что хранится и уходит в кнопки; дни – сколько дней до сегодня (None – за все время)
PERIODS = {"today": ("Сегодня", 0), "week": ("За неделю", 6), "month": ("За месяц", 29), "all": ("За все время", None)}
IMPORTANCE = {0: "Любые", 4: "Средние и важные (от 4)", 7: "Только важные (от 7)"}
ABROAD = {"": "Все новости", "exclude": "Без новостей о загранице", "only": "Только о загранице"}
SCOPES = {"federal": "Всероссийские", "regional": "Региональные"}
SORTS = {"new": "Сначала новые", "important": "Сначала важные"}


@dataclass
class Feed:
    period: str = "week"
    # приоритет от этого балла; 0 – любые
    min: int = 0
    # балл считать для всей страны, а не для моего региона
    general: bool = False
    # "" – любой регион, "mine" – мой, иначе код региона
    region: str = ""
    topic: int | None = None
    topic_name: str = ""
    # id источника, "federal", "regional" или "" – все
    source: str = ""
    source_name: str = ""
    abroad: str = ""
    sort: str = "new"
    q: str = ""
    page: int = 0

    @classmethod
    def load(cls, data: dict | None) -> "Feed":
        names = {field.name for field in fields(cls)}
        feed = cls(**{key: value for key, value in (data or {}).items() if key in names})
        if feed.period not in PERIODS:
            feed.period = "week"
        return feed

    def dump(self) -> dict[str, Any]:
        return asdict(self)

    def reset(self) -> "Feed":
        """Сбросить фильтры; слова поиска и порядок остаются."""
        return Feed(q=self.q, sort=self.sort)

    @property
    def filters(self) -> int:
        """Сколько фильтров выбрано: для кнопки «Фильтры (2)»."""
        return sum([self.period != "week", bool(self.min), self.general, bool(self.region), self.topic is not None,
                    bool(self.source), bool(self.abroad)])

    def params(self, today: date, my_region: str, utc_offset: int) -> dict[str, Any]:
        """Параметры /api/news для текущей страницы."""
        params: dict[str, Any] = {"utc_offset": utc_offset, "limit": PAGE_SIZE, "offset": self.page * PAGE_SIZE,
                                  "sort": self.sort}
        days = PERIODS[self.period][1]
        if days is not None:
            params["date_from"] = (today - timedelta(days=days)).isoformat()
            params["date_to"] = today.isoformat()
        if self.min:
            params["min_score"] = self.min
        if self.general:
            params["score"] = "general"
        if self.region:
            params["region"] = my_region if self.region == "mine" else self.region
        if self.topic is not None:
            params["topic"] = self.topic
        if self.source in SCOPES:
            params["source_scope"] = self.source
        elif self.source:
            params["source"] = self.source
        if self.abroad:
            params["abroad"] = self.abroad
        if self.q:
            params["q"] = self.q
        return params

    def describe(self, region_names: dict[str, str], my_region: str) -> list[str]:
        """Выбранный отбор обычными словами, для заголовка списка и меню фильтров."""
        parts = [PERIODS[self.period][0].lower()]
        if self.min:
            parts.append(f"приоритет от {self.min}" + (" для страны" if self.general else ""))
        elif self.general:
            parts.append("важность для страны")
        if self.region:
            code = my_region if self.region == "mine" else self.region
            parts.append(region_names.get(code, code) + (" (мой регион)" if self.region == "mine" else ""))
        if self.topic is not None:
            parts.append(f"тема «{self.topic_name or self.topic}»")
        if self.source:
            parts.append(SCOPES.get(self.source, self.source_name or "один источник").lower()
                         if self.source in SCOPES else f"источник {self.source_name or self.source}")
        if self.abroad:
            parts.append(ABROAD[self.abroad].lower())
        return parts

    def pages(self, total: int) -> int:
        return max(1, -(-total // PAGE_SIZE))

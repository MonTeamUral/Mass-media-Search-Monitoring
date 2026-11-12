from datetime import datetime
from sqlalchemy import BigInteger, Boolean, DateTime, Float, ForeignKey, Integer, SmallInteger, Text, func
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column
from pgvector.sqlalchemy import HALFVEC

from app.db import Base
from app.config import settings

class Industry(Base):
    __tablename__ = 'industries'

    code: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text)


class Region(Base):
    """Субъект РФ: двузначный код (66 – Свердловская область), название и федеральный округ."""

    __tablename__ = "regions"

    code: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    federal_district: Mapped[str] = mapped_column(Text)


class Topic(Base):
    """Тема статей: называет модель, одинаковые темы сводит ai-worker."""

    __tablename__ = "topics"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(Text)


class NewsTopic(Base):
    __tablename__ = "news_topics"

    news_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("news.id"), primary_key=True)
    topic_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("topics.id"), primary_key=True)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    email: Mapped[str] = mapped_column(Text)
    password_hash: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class UserConfig(Base):
    __tablename__ = "user_config"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    industry_code: Mapped[str | None] = mapped_column(Text, ForeignKey("industries.code"))
    task_text: Mapped[str] = mapped_column(Text, server_default="")
    task_embedding: Mapped[list[float] | None] = mapped_column(HALFVEC(settings.embeddings_dim))
    # мой регион: статьи о нем важнее для меня
    region_code: Mapped[str | None] = mapped_column(Text, ForeignKey("regions.code"))
    # шкала близости статей к задаче (app/services/news_feed.py, task_scale)
    task_sim_low: Mapped[float | None] = mapped_column(Float)
    task_sim_high: Mapped[float | None] = mapped_column(Float)
    task_sim_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class UserHiddenSource(Base):
    """Источник, который пользователь скрыл у себя: его статьи не попадают в ленту, главную и поиск."""

    __tablename__ = "user_hidden_sources"

    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    source_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("sources.id", ondelete="CASCADE"), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ApiToken(Base):
    """Ключ доступа для MCP. Хранится только SHA-256 хеш ключа, отзыв — через revoked_at."""

    __tablename__ = "api_tokens"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(Text)
    token_hash: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Source(Base):
    """Источник новостей. Список ведет тимлид, backend только читает (/api/stats и /api/sources)."""

    __tablename__ = "sources"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text)
    url: Mapped[str] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean)
    # надежность: official – госорганы и Банк России, media – СМИ, other – прочие
    trust: Mapped[str] = mapped_column(Text)
    # регион источника; None – всероссийский
    region_code: Mapped[str | None] = mapped_column(Text, ForeignKey("regions.code"))
    poll_interval_min: Mapped[int] = mapped_column(Integer)
    last_polled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class News(Base):
    """Новость. Пишут collector и ai-worker, backend только читает.

    Описаны не все колонки, а только нужные бэкенду (экраны кабинета, чат ассистента и MCP-поиск):
    модель не создаёт таблицу, поэтому лишние колонки в базе ей не мешают.
    """

    __tablename__ = "news"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    source_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("sources.id"))
    url: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text, server_default="")
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    status: Mapped[str] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)
    industry_codes: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default="{}")
    embedding: Mapped[list[float] | None] = mapped_column(HALFVEC(settings.embeddings_dim))
    indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # ключ исходной страницы в Garage (S3), ее сохраняет collector
    raw_key: Mapped[str | None] = mapped_column(Text)
    # адрес картинки статьи на сайте источника (collector ее не скачивает)
    image_url: Mapped[str | None] = mapped_column(Text)
    # тело статьи с разметкой для показа в кабинете (collector, ArticleHtml); текст для модели – в content
    content_html: Mapped[str | None] = mapped_column(Text)
    # приоритет (high, medium, low), причины для человека и признаки, из которых он сложился (ai-worker)
    priority: Mapped[str | None] = mapped_column(Text)
    priority_reasons: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default="{}")
    priority_factors: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default="{}")
    # сверка выжимки со статьей: ok, issues или null (еще не проверялась), расхождения – в summary_issues
    summary_check: Mapped[str | None] = mapped_column(Text)
    summary_issues: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default="{}")
    # регионы статьи (коды из regions) и зарубежье: no, affects_russia, only (ai-worker)
    regions: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default="{}")
    abroad: Mapped[str | None] = mapped_column(Text)
    # важность 1–10: для страны и для тех, чей регион есть в regions (ai-worker/app/priority.py)
    priority_score: Mapped[int | None] = mapped_column(SmallInteger)
    priority_score_local: Mapped[int | None] = mapped_column(SmallInteger)
    # сколько разных изданий написали о том же событии (ai-worker/app/rescale.py); null – еще не посчитано
    coverage: Mapped[int | None] = mapped_column(SmallInteger)
    # модель на статью не ответила, ответы для важности взяты у похожих статей
    priority_estimated: Mapped[bool] = mapped_column(Boolean, server_default="false")
    # ответы модели о новости, из которых считается важность; decision – решение властей ее словами
    priority_answers: Mapped[dict | None] = mapped_column(JSONB)

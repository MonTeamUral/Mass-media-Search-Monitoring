"""Поисковые запросы жителей (#33): о чем беспокоятся люди в регионе и по России.

Чтение открыто без токена, как и лента. Решения о запросах и слова-фильтры общие для всех пользователей,
поэтому менять их можно только после входа.
"""

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, status

from app.db import DbSession
from app.deps import CurrentUser
from app.errors import AppError, InvalidPeriodError, NotFoundError, UnknownRegionError, responses
from app.schemas import (
    QueryDecision,
    QueryMoods,
    SearchQueryDetail,
    SearchQueryPage,
    SearchSphere,
    StopPhrase,
    StopPhraseCreate,
)
from app.services import search_queries
from app.services.search_queries import Period

router = APIRouter(prefix="/api/queries", tags=["queries"])

QUERY_NOT_FOUND = "Запрос не найден: обновите страницу."

Region = Annotated[
    str | None,
    Query(pattern=r"^\d{2}$", description="Код региона из /api/regions; без него – вся Россия"),
]


class PhraseTooShortError(AppError):
    status_code = 422
    code = "validation_error"
    default_message = "Напишите слово или фразу: хотя бы две буквы или цифры."
    default_field = "phrase"


def query_period(
    date_from: Annotated[date | None, Query(description="Первый день периода; без дат – последние 7 дней")] = None,
    date_to: Annotated[date | None, Query(description="Последний день периода, включительно")] = None,
) -> Period:
    try:
        return search_queries.make_period(date_from, date_to)
    except search_queries.InvalidPeriod:
        raise InvalidPeriodError()


QueryPeriod = Annotated[Period, Depends(query_period)]


def unknown_region() -> UnknownRegionError:
    return UnknownRegionError(field="region")


@router.get(
    "/moods",
    response_model=QueryMoods,
    summary="О чем беспокоятся жители",
    description="Запросы-настроения по сферам жизни за период и за прошлый период такой же длины, сколько "
    "запросов скрыто как мусор и сколько еще не разобрано.",
    responses=responses(422),
)
async def query_moods(db: DbSession, period: QueryPeriod, region: Region = None):
    try:
        return await search_queries.moods(db, region, period)
    except search_queries.UnknownRegion:
        raise unknown_region()


@router.get(
    "",
    response_model=SearchQueryPage,
    summary="Поисковые запросы за период",
    description="Сначала самые частые. view: mood – настроения жителей, hidden – скрытые с причиной, all – все.",
    responses=responses(422),
)
async def list_queries(
    db: DbSession,
    period: QueryPeriod,
    region: Region = None,
    view: Annotated[Literal["mood", "hidden", "all"], Query()] = "mood",
    sphere: Annotated[int | None, Query(ge=0, description="Только эта сфера; 0 – настроения без сферы")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    try:
        return await search_queries.query_page(db, region, period, view, sphere, limit, offset)
    except search_queries.UnknownRegion:
        raise unknown_region()


@router.get("/spheres", response_model=list[SearchSphere], summary="Сферы жизни для настроений")
async def list_spheres(db: DbSession):
    return await search_queries.spheres(db)


@router.get("/stoplist", response_model=list[StopPhrase], summary="Слова-фильтры")
async def list_stoplist(db: DbSession):
    return await search_queries.stoplist(db)


@router.post(
    "/stoplist",
    response_model=StopPhrase,
    status_code=status.HTTP_201_CREATED,
    summary="Добавить слово-фильтр",
    description="Запросы, где есть это слово или фраза целиком, сразу скрываются. Такое слово уже есть – "
    "возвращается оно.",
    responses=responses(401, 422),
)
async def add_stop_phrase(body: StopPhraseCreate, user: CurrentUser, db: DbSession):
    try:
        return await search_queries.add_stop_phrase(db, body.phrase)
    except search_queries.PhraseTooShort:
        raise PhraseTooShortError()


@router.delete(
    "/stoplist/{id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Убрать слово-фильтр",
    description="Скрытые из-за него запросы снова показываются по разметке модели.",
    responses=responses(401, 422),
)
async def delete_stop_phrase(id: int, user: CurrentUser, db: DbSession):
    await search_queries.delete_stop_phrase(db, id)


@router.get(
    "/{id}",
    response_model=SearchQueryDetail,
    summary="Запрос подробно",
    description="Объем по дням за все собранные дни региона (если в регионе запроса не было – по всем регионам) "
    "и похожие по смыслу статьи.",
    responses=responses(404, 422),
)
async def get_query(id: int, db: DbSession, region: Region = None):
    try:
        detail = await search_queries.query_detail(db, id, region)
    except search_queries.UnknownRegion:
        raise unknown_region()
    if detail is None:
        raise NotFoundError(QUERY_NOT_FOUND)
    return detail


@router.put(
    "/{id}/decision",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Показать или скрыть запрос",
    description="Решение человека сильнее разметки модели и слов-фильтров и действует для всех пользователей.",
    responses=responses(401, 404, 422),
)
async def decide(id: int, body: QueryDecision, user: CurrentUser, db: DbSession):
    if not await search_queries.set_decision(db, id, body.decision):
        raise NotFoundError(QUERY_NOT_FOUND)

import logging

from fastapi import APIRouter
from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert

from app.db import DbSession
from app.deps import CurrentUser
from app.errors import UnknownIndustryError, UnknownRegionError, responses
from app.models import Industry, Region, UserConfig
from app.schemas import Focus, FocusUpdate
from app.services.embeddings import Embeddings, EmbeddingsError
from app.services.news_feed import task_scale

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["focus"])


@router.get("/focus", response_model=Focus, summary="Фокус пользователя", responses=responses(401))
async def get_focus(user: CurrentUser, db: DbSession):
    config = await db.get(UserConfig, user.id)
    if config is None:
        return Focus(industry_code=None, task_text="", region_code=None, updated_at=None)
    return config


@router.put("/focus", response_model=Focus, summary="Сохранить фокус", responses=responses(401, 422))
async def update_focus(data: FocusUpdate, user: CurrentUser, db: DbSession, embeddings: Embeddings):
    if data.industry_code is not None and await db.get(Industry, data.industry_code) is None:
        raise UnknownIndustryError()
    if data.region_code is not None and await db.get(Region, data.region_code) is None:
        raise UnknownRegionError()

    task_embedding = None
    if data.task_text:
        try:
            task_embedding = await embeddings.embed_one(data.task_text)
        except EmbeddingsError:
            logger.warning("Не удалось посчитать вектор задачи для user_id=%s", user.id, exc_info=True)

    # шкала близости статей к новой задаче: по ней считается «для вас»
    low = high = None
    if task_embedding is not None:
        low, high = await task_scale(db, task_embedding)
    values = {
        "industry_code": data.industry_code,
        "task_text": data.task_text,
        "task_embedding": task_embedding,
        "region_code": data.region_code,
        "task_sim_low": low,
        "task_sim_high": high,
        "task_sim_at": func.now() if task_embedding is not None else None,
        "updated_at": func.now(),
    }
    stmt = (
        insert(UserConfig)
        .values(user_id=user.id, **values)
        .on_conflict_do_update(index_elements=[UserConfig.user_id], set_=values)
        .returning(UserConfig)
    )
    config = await db.scalar(stmt, execution_options={"populate_existing": True})
    await db.commit()
    return config
from fastapi import APIRouter
from sqlalchemy import select

from app.db import DbSession
from app import models, schemas

router = APIRouter(prefix="/api", tags=["focus"])

@router.get("/industries", response_model=list[schemas.Industry], summary="Справочник отраслей")
async def list_industries(db: DbSession):
    stmt = select(models.Industry).order_by(models.Industry.code == "other", models.Industry.name)
    result = await db.scalars(stmt)
    return result.all()
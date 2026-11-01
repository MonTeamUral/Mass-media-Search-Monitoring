from fastapi import APIRouter
from sqlalchemy import select

from app.db import DbSession
from app.models import Industry
from app.schemas import IndustryOut

router = APIRouter(prefix="/api", tags=["focus"])

@router.get("/industries", response_model=list[IndustryOut], summary="Справочник отраслей")
async def list_industries(db: DbSession):
    stmt = select(Industry).order_by(Industry.code == "other", Industry.name)
    result = await db.scalars(stmt)
    return result.all()
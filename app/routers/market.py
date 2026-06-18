"""거래소 시세 조회 API.

모듈 A(시세 예측), B(효율 분석)가 이 위에 얹힌다.
지금은 "쌓인 시세를 시계열로 돌려주는" 기본 조회까지 구현.
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_session
from app.models import MarketPriceSnapshot
from app.schemas import PriceHistoryOut, PriceSnapshotOut

router = APIRouter(prefix="/api/market", tags=["market"])


@router.get("/items", response_model=list[str])
async def list_tracked_items(session: AsyncSession = Depends(get_session)) -> list[str]:
    """현재까지 수집된 적이 있는 아이템 이름 목록."""
    result = await session.execute(
        select(MarketPriceSnapshot.item_name).distinct()
    )
    return [row[0] for row in result.all()]


@router.get("/items/{item_name}/history", response_model=PriceHistoryOut)
async def get_price_history(
    item_name: str,
    limit: int = Query(default=100, ge=1, le=1000),
    session: AsyncSession = Depends(get_session),
) -> PriceHistoryOut:
    """한 아이템의 시계열 시세 (최신순). 모듈 A 예측의 입력 데이터가 된다."""
    result = await session.execute(
        select(MarketPriceSnapshot)
        .where(MarketPriceSnapshot.item_name == item_name)
        .order_by(desc(MarketPriceSnapshot.collected_at))
        .limit(limit)
    )
    rows = result.scalars().all()
    if not rows:
        raise HTTPException(
            status_code=404, detail=f"'{item_name}' 의 수집된 시세가 없습니다."
        )
    return PriceHistoryOut(
        item_name=item_name,
        count=len(rows),
        points=[PriceSnapshotOut.model_validate(r) for r in rows],
    )

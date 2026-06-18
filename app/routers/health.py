"""헬스체크 / 수동 수집 트리거."""
from fastapi import APIRouter

from app.collectors.market import collect_market_prices

router = APIRouter(tags=["system"])


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.post("/collect/run")
async def run_collect_now() -> dict[str, int]:
    """스케줄을 기다리지 않고 지금 즉시 한 번 수집한다. (개발/시연용)"""
    saved = await collect_market_prices()
    return {"saved": saved}

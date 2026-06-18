"""거래소 시세 수집기.

설정에 등록된 아이템들의 현재 시세를 OpenAPI에서 가져와
market_price_snapshot 테이블에 한 행씩 적재한다.
스케줄러가 주기적으로 collect_market_prices() 를 호출한다.
"""
import logging

from app.config import get_settings
from app.database import AsyncSessionLocal
from app.lostark.client import LostArkAPIError, LostArkClient
from app.models import MarketPriceSnapshot

logger = logging.getLogger(__name__)


async def collect_market_prices() -> int:
    """설정된 아이템들의 시세를 수집해 저장. 저장한 행 수를 반환."""
    settings = get_settings()
    item_names = settings.item_name_list
    if not item_names:
        logger.info("수집 대상 아이템이 없습니다. (COLLECT_ITEM_NAMES 확인)")
        return 0

    client = LostArkClient()
    saved = 0

    async with AsyncSessionLocal() as session:
        for name in item_names:
            try:
                items = await client.search_market_items(name)
            except LostArkAPIError as exc:
                logger.error("'%s' 시세 조회 실패: %s", name, exc)
                continue

            # 검색 결과 중 이름이 정확히 일치하는 것만 저장 (부분일치 노이즈 제거)
            for item in items:
                if item.get("Name") != name:
                    continue
                snapshot = MarketPriceSnapshot(
                    item_id=item.get("Id"),
                    item_name=item.get("Name", name),
                    current_min_price=item.get("CurrentMinPrice"),
                    recent_price=item.get("RecentPrice"),
                    yday_avg_price=item.get("YDayAvgPrice"),
                    trade_count=item.get("TradeRemainCount"),
                )
                session.add(snapshot)
                saved += 1

        await session.commit()

    logger.info("시세 수집 완료: %d개 스냅샷 저장", saved)
    return saved

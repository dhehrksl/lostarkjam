"""데모용 합성 시세 데이터 시딩.

실데이터가 며칠 쌓이기 전에 예측 API를 시연/테스트하기 위한 가짜 시계열을 넣는다.
실데이터와 섞이지 않도록 아이템 이름에 '[데모] ' 접두어를 붙인다.

실행:   python -m scripts.seed_demo
정리:   같은 스크립트가 기존 데모행을 먼저 지우고 다시 넣으므로 반복 실행해도 안전.
        완전 삭제는 loark.db 파일을 지우거나 DELETE ... WHERE item_name LIKE '[데모]%'.
"""
import asyncio
import math
import random
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete

from app.database import AsyncSessionLocal, Base, engine
from app.models import MarketPriceSnapshot

# 데모 시나리오: (이름, 시작가, 시간당 추세, 노이즈폭)
DEMO_ITEMS = [
    ("[데모] 운명의 파괴석", 280.0, +1.2, 6.0),   # 완만한 상승
    ("[데모] 운명의 수호석", 60.0, -0.4, 3.0),    # 완만한 하락
]
POINTS = 48          # 48시간치
STEP_HOURS = 1


async def main() -> None:
    random.seed(42)  # 재현 가능하게 고정
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    now = datetime.now(timezone.utc)
    async with AsyncSessionLocal() as session:
        # 기존 데모행 제거 (idempotent)
        await session.execute(
            delete(MarketPriceSnapshot).where(
                MarketPriceSnapshot.item_name.like("[데모]%")
            )
        )

        total = 0
        for name, base_price, trend_per_hour, noise in DEMO_ITEMS:
            for i in range(POINTS):
                ts = now - timedelta(hours=(POINTS - 1 - i) * STEP_HOURS)
                # 추세 + 약한 사인파(주기성) + 랜덤 노이즈
                price = (
                    base_price
                    + trend_per_hour * i
                    + 3.0 * math.sin(i / 6.0)
                    + random.uniform(-noise, noise)
                )
                price = max(1, round(price))
                session.add(
                    MarketPriceSnapshot(
                        item_id=None,
                        item_name=name,
                        current_min_price=price,
                        recent_price=price,
                        yday_avg_price=float(price),
                        trade_count=random.randint(100, 5000),
                        collected_at=ts,
                    )
                )
                total += 1
        await session.commit()

    print(f"데모 데이터 {total}건 시딩 완료. 아이템: {[d[0] for d in DEMO_ITEMS]}")


if __name__ == "__main__":
    asyncio.run(main())

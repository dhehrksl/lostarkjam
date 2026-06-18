"""데이터베이스 모델 (시계열 시세 저장).

핵심 설계 의도 (면접 단골 질문 대비):
- 시세는 "스냅샷"으로 쌓는다. 한 아이템을 여러 시점에 반복 저장 → 시계열이 된다.
- (item_name, collected_at) 조합으로 조회가 잦으므로 복합 인덱스를 건다.
- 가격은 정수(골드)이므로 BigInteger. 부동소수점 오차를 피한다.
"""
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Index, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class MarketPriceSnapshot(Base):
    """거래소 아이템의 특정 시점 시세 스냅샷.

    수집기가 주기적으로 한 행씩 INSERT 한다.
    이 테이블이 쌓이면 추세 분석·예측의 원천 데이터가 된다.
    """

    __tablename__ = "market_price_snapshot"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # 로스트아크 OpenAPI가 주는 아이템 식별 정보
    item_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    item_name: Mapped[str] = mapped_column(String(200), nullable=False)

    # 시세 (단위: 골드)
    current_min_price: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    recent_price: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    yday_avg_price: Mapped[float | None] = mapped_column(nullable=True)
    trade_count: Mapped[int | None] = mapped_column(BigInteger, nullable=True)

    # 수집 시각 (서버 시각으로 자동 기록)
    collected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        # "이 아이템의 시간순 시세" 조회를 빠르게 하기 위한 복합 인덱스
        Index("ix_item_time", "item_name", "collected_at"),
    )

    def __repr__(self) -> str:  # 디버깅용
        return (
            f"<MarketPriceSnapshot {self.item_name} "
            f"min={self.current_min_price} at={self.collected_at}>"
        )

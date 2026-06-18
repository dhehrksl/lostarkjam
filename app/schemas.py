"""API 응답용 Pydantic 스키마.

ORM 모델(DB)과 API 응답(외부 노출)을 분리하는 것이 좋은 관례다.
- DB 모델이 바뀌어도 API 계약을 따로 지킬 수 있고
- 외부에 노출하면 안 되는 필드를 자연스럽게 가린다.
"""
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class PriceSnapshotOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    item_name: str
    current_min_price: int | None
    recent_price: int | None
    yday_avg_price: float | None
    trade_count: int | None
    collected_at: datetime


class PriceHistoryOut(BaseModel):
    """한 아이템의 시계열 시세."""

    item_name: str
    count: int
    points: list[PriceSnapshotOut]


class PredictionOut(BaseModel):
    """시세 예측 결과 (모듈 A)."""

    item_name: str
    model: str
    n_points: int            # 예측에 쓴 관측 수
    last_price: float        # 직전 실제 가격
    predicted_price: float   # 다음 시점 예측 가격
    change_ratio: float      # 변화율 (예: 0.03 = +3%)
    trend: str               # up | down | flat
    backtest_mae: float | None  # 모델 평균절대오차 (낮을수록 신뢰)

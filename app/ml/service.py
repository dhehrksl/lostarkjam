"""예측 서비스: DB의 시계열을 모델에 태워 다음 시세를 예측한다.

흐름:
  1. DB에서 해당 아이템의 시세 시계열을 시간순으로 로드
  2. 경과시간(t) / 가격(y) 배열로 변환
  3. 선택한 모델로 학습 → 다음 시점 예측
  4. walk-forward 백테스트로 MAE(평균절대오차)를 구해 신뢰도를 같이 제공
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ml.predictor import build_predictor
from app.models import MarketPriceSnapshot

# 예측을 시도할 최소 관측 수. 이보다 적으면 "데이터 부족"으로 처리.
MIN_POINTS = 5


class InsufficientDataError(Exception):
    """예측에 필요한 데이터가 부족할 때."""

    def __init__(self, have: int, need: int) -> None:
        self.have = have
        self.need = need
        super().__init__(f"데이터 부족: {have}개 (최소 {need}개 필요)")


@dataclass
class PredictionResult:
    item_name: str
    model: str
    n_points: int
    last_price: float
    predicted_price: float
    change_ratio: float          # (예측 - 직전) / 직전
    trend: str                   # "up" | "down" | "flat"
    backtest_mae: float | None   # 모델 오차(낮을수록 좋음). 점이 적으면 None.


async def _load_series(
    session: AsyncSession, item_name: str
) -> tuple[np.ndarray, np.ndarray]:
    """아이템의 (경과초, 가격) 시계열을 시간 오름차순으로 반환."""
    result = await session.execute(
        select(
            MarketPriceSnapshot.collected_at,
            MarketPriceSnapshot.current_min_price,
        )
        .where(MarketPriceSnapshot.item_name == item_name)
        .order_by(MarketPriceSnapshot.collected_at.asc())
    )
    rows = [(ts, price) for ts, price in result.all() if price is not None]
    if not rows:
        return np.array([]), np.array([])

    t0 = rows[0][0]
    t = np.array([(ts - t0).total_seconds() for ts, _ in rows], dtype=float)
    y = np.array([float(price) for _, price in rows], dtype=float)
    return t, y


def _backtest_mae(model_name: str, t: np.ndarray, y: np.ndarray) -> float | None:
    """walk-forward 백테스트.

    i번째 시점을 [0:i]로 학습해 예측하고 실제값과의 오차를 누적 → 평균절대오차.
    '미래를 안 본다'는 시계열 평가 원칙을 지킨다.
    """
    if len(y) < MIN_POINTS + 1:
        return None
    errors = []
    for i in range(MIN_POINTS, len(y)):
        model = build_predictor(model_name)
        model.fit(t[:i], y[:i])
        pred = model.predict(float(t[i]))
        errors.append(abs(pred - y[i]))
    return float(np.mean(errors)) if errors else None


async def predict_price(
    session: AsyncSession, item_name: str, model_name: str = "linear_trend"
) -> PredictionResult:
    t, y = await _load_series(session, item_name)
    if len(y) < MIN_POINTS:
        raise InsufficientDataError(have=len(y), need=MIN_POINTS)

    # 다음 시점 = 마지막 시각 + 관측 간격의 중앙값 (불규칙 수집에도 견고)
    deltas = np.diff(t)
    step = float(np.median(deltas)) if len(deltas) else 3600.0
    t_next = float(t[-1]) + step

    model = build_predictor(model_name)
    model.fit(t, y)
    predicted = model.predict(t_next)

    last = float(y[-1])
    change_ratio = (predicted - last) / last if last else 0.0
    if change_ratio > 0.005:
        trend = "up"
    elif change_ratio < -0.005:
        trend = "down"
    else:
        trend = "flat"

    return PredictionResult(
        item_name=item_name,
        model=model_name,
        n_points=len(y),
        last_price=last,
        predicted_price=round(predicted, 2),
        change_ratio=round(change_ratio, 4),
        trend=trend,
        backtest_mae=(
            round(m, 2) if (m := _backtest_mae(model_name, t, y)) is not None else None
        ),
    )

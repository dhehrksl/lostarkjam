"""시세 예측 API (모듈 A).

GET /api/predict/{item_name}?model=linear_trend
  → 다음 시점 시세 예측 + 추세(오를까/내릴까) + 백테스트 오차
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_session
from app.ml.predictor import REGISTRY
from app.ml.service import InsufficientDataError, predict_price
from app.schemas import PredictionOut

router = APIRouter(prefix="/api/predict", tags=["predict"])


@router.get("/models", response_model=list[str])
async def list_models() -> list[str]:
    """선택 가능한 예측 모델 이름들."""
    return list(REGISTRY.keys())


@router.get("/{item_name}", response_model=PredictionOut)
async def predict(
    item_name: str,
    model: str = Query(
        default="linear_trend",
        description="예측 모델: naive | moving_average | linear_trend",
    ),
    session: AsyncSession = Depends(get_session),
) -> PredictionOut:
    if model not in REGISTRY:
        raise HTTPException(
            status_code=400,
            detail=f"알 수 없는 모델 '{model}'. 가능: {list(REGISTRY.keys())}",
        )
    try:
        result = await predict_price(session, item_name, model)
    except InsufficientDataError as exc:
        # 데이터가 더 쌓일 때까지 친절히 안내 (422: 처리는 했으나 데이터 부족)
        raise HTTPException(
            status_code=422,
            detail=(
                f"'{item_name}' 예측 불가 — {exc}. "
                f"서버를 켜두고 시세가 더 쌓이면 가능합니다."
            ),
        ) from exc

    return PredictionOut(
        item_name=result.item_name,
        model=result.model,
        n_points=result.n_points,
        last_price=result.last_price,
        predicted_price=result.predicted_price,
        change_ratio=result.change_ratio,
        trend=result.trend,
        backtest_mae=result.backtest_mae,
    )

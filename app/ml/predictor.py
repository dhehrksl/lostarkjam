"""시세 예측 모델들.

설계 의도 (면접 핵심):
- 모든 예측기를 같은 인터페이스(BasePredictor)로 맞춘다.
  → 데이터가 적은 지금은 단순 모델, 쌓이면 복잡한 모델로 "교체만" 하면 된다.
  → 이게 좋은 ML 엔지니어링(추상화/교체 가능성)이자 MLOps 마인드다.
- 적은 데이터에 무거운 딥러닝을 쓰지 않는 건 "정직한 모델 선택"이다.

입력: t (각 관측의 경과 시간[초], 1D), y (그 시점 가격, 1D)
출력: 다음 시점의 예측 가격(float)
"""
from __future__ import annotations

import numpy as np
from sklearn.linear_model import LinearRegression


class BasePredictor:
    """예측기 공통 인터페이스."""

    name = "base"

    def fit(self, t: np.ndarray, y: np.ndarray) -> "BasePredictor":
        raise NotImplementedError

    def predict(self, t_next: float) -> float:
        raise NotImplementedError


class NaivePredictor(BasePredictor):
    """직전값 그대로 예측. 가장 단순한 baseline.

    다른 모델은 최소한 이것보다는 나아야 의미가 있다 (비교 기준).
    """

    name = "naive"

    def fit(self, t: np.ndarray, y: np.ndarray) -> "NaivePredictor":
        self._last = float(y[-1])
        return self

    def predict(self, t_next: float) -> float:
        return self._last


class MovingAveragePredictor(BasePredictor):
    """최근 window개의 평균으로 예측. 노이즈에 둔감(스무딩)."""

    name = "moving_average"

    def __init__(self, window: int = 5) -> None:
        self.window = window

    def fit(self, t: np.ndarray, y: np.ndarray) -> "MovingAveragePredictor":
        self._avg = float(np.mean(y[-self.window :]))
        return self

    def predict(self, t_next: float) -> float:
        return self._avg


class LinearTrendPredictor(BasePredictor):
    """시간에 대한 선형회귀. 기울기(slope)가 곧 추세(오름/내림)다.

    예측값뿐 아니라 slope 부호로 '오를까/내릴까'를 설명할 수 있어
    면접에서 해석을 말하기 좋다.
    """

    name = "linear_trend"

    def fit(self, t: np.ndarray, y: np.ndarray) -> "LinearTrendPredictor":
        self._model = LinearRegression()
        self._model.fit(t.reshape(-1, 1), y)
        self.slope = float(self._model.coef_[0])
        return self

    def predict(self, t_next: float) -> float:
        return float(self._model.predict(np.array([[t_next]]))[0])


# 이름으로 예측기를 고르는 레지스트리. 라우터에서 ?model= 로 선택.
REGISTRY: dict[str, type[BasePredictor]] = {
    NaivePredictor.name: NaivePredictor,
    MovingAveragePredictor.name: MovingAveragePredictor,
    LinearTrendPredictor.name: LinearTrendPredictor,
}


def build_predictor(model_name: str) -> BasePredictor:
    if model_name not in REGISTRY:
        raise KeyError(model_name)
    return REGISTRY[model_name]()

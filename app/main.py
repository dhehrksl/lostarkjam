"""FastAPI 애플리케이션 진입점.

실행:
  uvicorn app.main:app --reload

lifespan에서:
  - 시작 시 DB 테이블 생성 + 스케줄러 가동
  - 종료 시 스케줄러 정리
"""
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.database import Base, engine
from app.routers import arkgrid, health, market, predict
from app.scheduler import shutdown_scheduler, start_scheduler

STATIC_DIR = Path(__file__).parent / "static"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # --- 시작 ---
    async with engine.begin() as conn:
        # 데모/초기 개발 단계에선 자동 생성. 운영에선 Alembic 마이그레이션으로 전환.
        await conn.run_sync(Base.metadata.create_all)
    start_scheduler()
    yield
    # --- 종료 ---
    shutdown_scheduler()
    await engine.dispose()


app = FastAPI(
    title="로스트아크 데이터 분석 플랫폼",
    description=(
        "공식 OpenAPI로 거래소 시세를 시계열로 수집·저장하고, "
        "추세 분석·예측의 기반 데이터를 제공한다."
    ),
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(health.router)
app.include_router(market.router)
app.include_router(predict.router)
app.include_router(arkgrid.router)


@app.get("/", include_in_schema=False)
async def root() -> RedirectResponse:
    # 루트로 들어오면 대시보드(UI)로 보낸다.
    return RedirectResponse(url="/ui/")


# 정적 대시보드(데모 UI)를 /ui/ 에 서빙. html=True 면 /ui/ 가 index.html.
app.mount("/ui", StaticFiles(directory=STATIC_DIR, html=True), name="ui")

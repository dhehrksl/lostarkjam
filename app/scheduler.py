"""백그라운드 스케줄러 (APScheduler).

FastAPI 앱이 떠 있는 동안 주기적으로 시세 수집 작업을 돌린다.
면접 포인트: "수집을 어떻게 자동화했나?" → 앱 내장 스케줄러로 N분마다 실행.
(규모가 커지면 Celery/별도 워커로 분리하는 게 다음 단계라고 말하면 좋다.)
"""
import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.collectors.market import collect_market_prices
from app.config import get_settings

logger = logging.getLogger(__name__)

scheduler = AsyncIOScheduler()


def start_scheduler() -> None:
    settings = get_settings()
    interval = max(1, settings.collect_interval_minutes)
    scheduler.add_job(
        collect_market_prices,
        trigger="interval",
        minutes=interval,
        id="collect_market_prices",
        replace_existing=True,
        next_run_time=None,  # 앱 시작 직후 즉시 1회 돌리고 싶으면 datetime.now()로 바꾸면 됨
    )
    scheduler.start()
    logger.info("스케줄러 시작: %d분마다 시세 수집", interval)


def shutdown_scheduler() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)
        logger.info("스케줄러 종료")

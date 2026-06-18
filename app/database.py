"""비동기 SQLAlchemy 2.0 엔진 / 세션 설정."""
from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.config import get_settings

settings = get_settings()

# echo=True 로 두면 실행되는 SQL이 콘솔에 찍혀서 학습/디버깅에 좋다.
engine = create_async_engine(settings.database_url, echo=False, pool_pre_ping=True)

AsyncSessionLocal = async_sessionmaker(
    bind=engine, class_=AsyncSession, expire_on_commit=False
)


class Base(DeclarativeBase):
    """모든 ORM 모델의 베이스."""


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI 의존성. 요청마다 세션을 열고 닫는다."""
    async with AsyncSessionLocal() as session:
        yield session

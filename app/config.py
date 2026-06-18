"""애플리케이션 설정.

.env 파일에서 값을 읽어온다. (pydantic-settings)
환경변수 > .env 순으로 우선한다.
"""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # 로스트아크 OpenAPI
    lostark_api_key: str = ""
    lostark_base_url: str = "https://developer-lostark.game.onstove.com"

    # 데이터베이스
    # 기본값: 설치 불필요한 로컬 SQLite. (loark.db 파일 하나로 동작)
    # 배포/PostgreSQL로 전환하려면 .env 에서 아래로 바꾼다:
    #   DATABASE_URL=postgresql+asyncpg://loark:loark@localhost:5432/loark
    database_url: str = "sqlite+aiosqlite:///./loark.db"

    # 수집기
    collect_item_names: str = "운명의 파괴석,운명의 수호석"
    collect_interval_minutes: int = 60

    @property
    def item_name_list(self) -> list[str]:
        """COLLECT_ITEM_NAMES 문자열을 리스트로 변환."""
        return [name.strip() for name in self.collect_item_names.split(",") if name.strip()]


@lru_cache
def get_settings() -> Settings:
    """설정 싱글턴. lru_cache로 한 번만 로드한다."""
    return Settings()

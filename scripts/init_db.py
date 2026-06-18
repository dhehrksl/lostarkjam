"""테이블을 수동으로 생성하는 스크립트.

앱을 띄우면 lifespan에서 자동 생성되지만,
DB 연결만 따로 확인하고 싶을 때 쓴다.

실행:  python -m scripts.init_db
"""
import asyncio

from app.database import Base, engine
from app import models  # noqa: F401  (모델 등록을 위해 import 필요)


async def main() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await engine.dispose()
    print("테이블 생성 완료.")


if __name__ == "__main__":
    asyncio.run(main())

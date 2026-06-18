"""로스트아크 공식 OpenAPI 클라이언트.

문서: https://developer-lostark.game.onstove.com

면접에서 설명할 포인트:
- 인증: 발급받은 JWT를 Authorization: bearer <token> 헤더로 전달.
- 레이트리밋: 분당 100회 제한. 429가 오면 일정 시간 백오프 후 재시도.
- 거래소(Markets) 검색은 POST /markets/items 에 검색 조건을 JSON 바디로 보낸다.
"""
import asyncio
import logging
from typing import Any

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)


class LostArkAPIError(Exception):
    """OpenAPI 호출 실패를 감싸는 예외."""


class LostArkClient:
    def __init__(self, api_key: str | None = None, base_url: str | None = None) -> None:
        settings = get_settings()
        self.api_key = api_key or settings.lostark_api_key
        self.base_url = base_url or settings.lostark_base_url
        if not self.api_key:
            raise LostArkAPIError(
                "LOSTARK_API_KEY 가 비어 있습니다. .env 에 발급받은 토큰을 넣어주세요."
            )

    @property
    def _headers(self) -> dict[str, str]:
        return {
            "accept": "application/json",
            "authorization": f"bearer {self.api_key}",
            "content-type": "application/json",
        }

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        max_retries: int = 3,
    ) -> Any:
        """레이트리밋(429) 백오프 재시도를 포함한 공통 요청 함수."""
        url = f"{self.base_url}{path}"
        async with httpx.AsyncClient(timeout=15.0) as client:
            for attempt in range(1, max_retries + 1):
                resp = await client.request(
                    method, url, headers=self._headers, json=json
                )

                if resp.status_code == 429:
                    # 레이트리밋. Retry-After 헤더가 있으면 그만큼, 없으면 지수 백오프.
                    wait = int(resp.headers.get("Retry-After", 2**attempt))
                    logger.warning("레이트리밋(429). %s초 대기 후 재시도", wait)
                    await asyncio.sleep(wait)
                    continue

                if resp.status_code >= 400:
                    raise LostArkAPIError(
                        f"{method} {path} → {resp.status_code}: {resp.text[:200]}"
                    )

                return resp.json()

        raise LostArkAPIError(f"{method} {path} → 재시도 {max_retries}회 초과")

    async def search_market_items(
        self, item_name: str, page_no: int = 1
    ) -> list[dict[str, Any]]:
        """거래소에서 이름으로 아이템을 검색해 현재 시세 목록을 반환.

        반환 항목 예시 키:
          Id, Name, CurrentMinPrice, RecentPrice, YDayAvgPrice, TradeRemainCount ...
        """
        body = {
            "Sort": "CURRENT_MIN_PRICE",
            "CategoryCode": 50000,  # 강화 재료 카테고리 (필요시 조정/확장)
            "ItemName": item_name,
            "PageNo": page_no,
            "SortCondition": "ASC",
        }
        data = await self._request("POST", "/markets/items", json=body)
        # 응답은 {"PageNo":..., "Items":[...]} 형태
        return data.get("Items", []) if isinstance(data, dict) else []

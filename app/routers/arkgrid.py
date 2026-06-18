"""아크그리드 최적화 API.

POST /api/arkgrid/optimize         : 보유 젬·코어를 받아 최적 배치를 반환
POST /api/arkgrid/compare-current  : 현재 배치 vs 최적 배치 비교
POST /api/arkgrid/compare-modes    : 포인트우선/균형/스탯우선 3모드 동시 비교
POST /api/arkgrid/topn             : 상위 N개 차선책
POST /api/arkgrid/sensitivity      : 젬별 한계기여도(교체 추천) + 병목
GET  /api/arkgrid/presets          : 게임 상수 프리셋(등급·단계·전투옵션·젬종류)
GET  /api/arkgrid/sample           : 입력 형식 예시(프론트/테스트용)

최적화는 외부 API를 호출하지 않는 순수 CPU 계산이라 레이트리밋과 무관하다.
다만 CP-SAT는 동기 CPU 바운드라, 이벤트 루프를 막지 않도록 스레드풀로 오프로딩한다.
"""
from fastapi import APIRouter, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from app.arkgrid.models import (
    CombatOption,
    CombatStat,
    CompareResponse,
    CurrentVsBest,
    Gem,
    GemKind,
    OptimizeMode,
    OptimizeRequest,
    OptimizeResult,
    SensitivityResponse,
    TopNResponse,
)
from app.arkgrid.presets import (
    COMBAT_STAT_LABELS,
    COMBAT_STAT_ROLE,
    COMBAT_VALUE,
    CORE_TYPES,
    GEM_TYPES,
    GRADE_STAGES,
    GRADE_WILLPOWER,
    IS_ESTIMATE,
    STAGE_REWARD,
    default_cores,
)
from app.arkgrid.solver import (
    compare_modes,
    current_vs_best,
    optimize,
    optimize_topn,
    sensitivity,
)

router = APIRouter(prefix="/api/arkgrid", tags=["arkgrid"])


@router.post("/optimize", response_model=OptimizeResult)
async def optimize_grid(req: OptimizeRequest) -> OptimizeResult:
    return await run_in_threadpool(optimize, req)


@router.post("/compare-current", response_model=CurrentVsBest)
async def compare_current(req: OptimizeRequest) -> CurrentVsBest:
    """기능1: current_placement(현재 배치) vs 최적 배치 비교 + 개선폭."""
    return await run_in_threadpool(current_vs_best, req)


@router.post("/compare-modes", response_model=CompareResponse)
async def compare_modes_endpoint(req: OptimizeRequest) -> CompareResponse:
    """기능2: 포인트 우선 / 균형 / 스탯 우선 3모드를 동시에 계산해 비교."""
    return await run_in_threadpool(compare_modes, req)


@router.post("/topn", response_model=TopNResponse)
async def topn(req: OptimizeRequest, n: int = Query(default=5, ge=1, le=20)) -> TopNResponse:
    """기능3: 최적해 포함 상위 N개 서로 다른 배치(차선책)."""
    return await run_in_threadpool(optimize_topn, req, n)


@router.post("/sensitivity", response_model=SensitivityResponse)
async def sensitivity_analysis(req: OptimizeRequest) -> SensitivityResponse:
    """기능4: 젬별 한계기여도(교체 추천) + 병목 코어."""
    return await run_in_threadpool(sensitivity, req)


@router.get("/presets")
async def get_presets() -> dict:
    """게임 상수 프리셋: 등급별 의지력/단계/보상, 코어 6종, 젬 6종, 전투옵션 환산표."""
    return {
        "is_estimate": IS_ESTIMATE,
        "grades": [
            {
                "grade": g,
                "willpower": GRADE_WILLPOWER[g],
                "stages": GRADE_STAGES[g],
                "stage_reward": STAGE_REWARD[g],
            }
            for g in GRADE_WILLPOWER
        ],
        "core_types": CORE_TYPES,
        "gem_types": GEM_TYPES,
        "combat_value": COMBAT_VALUE,
        "combat_labels": COMBAT_STAT_LABELS,
        "combat_role": COMBAT_STAT_ROLE,
        "modes": [
            {"value": OptimizeMode.point_first.value, "label": "포인트 우선"},
            {"value": OptimizeMode.balanced.value, "label": "균형"},
            {"value": OptimizeMode.stat_first.value, "label": "스탯 우선"},
        ],
    }


class OcrRequest(BaseModel):
    image: str          # data URL 또는 base64 PNG/JPEG
    mode: str = "text"  # "text"(한글+숫자) | "digits"(숫자만)


@router.post("/ocr")
async def ocr(req: OcrRequest) -> dict:
    """인게임 캡처 셀 OCR(EasyOCR). 캡처 UI가 셀 이미지를 보내면 텍스트를 반환.

    easyocr 미설치 시 503으로 안내한다(서버 기동 자체는 막지 않음).
    리더 초기화/추론은 동기 CPU 바운드라 스레드풀로 오프로딩한다.
    """
    from app.arkgrid import ocr as ocr_mod

    try:
        return await run_in_threadpool(ocr_mod.recognize, req.image, req.mode)
    except ModuleNotFoundError as e:
        raise HTTPException(
            status_code=503,
            detail=f"OCR 엔진 미설치: {e}. `pip install easyocr` 후 서버를 재시작하세요.",
        )


@router.get("/sample", response_model=OptimizeRequest)
async def sample() -> OptimizeRequest:
    """기본 입력: 6개 프리셋 코어(유물) + 실제 옵션 구조의 예시 젬들.

    젬 의지력은 3~5로 작아서(의지력 효율 반영), 코어 공급의지력 15 안에 3~4개가 들어간다.
    각 젬은 질서/혼돈 포인트(point) + 부가 전투옵션(combat_options)을 가진다.
    """
    def og(i, wp, pt, opts):
        return Gem(id=f"질서젬{i}", kind=GemKind.order, willpower_cost=wp, point=pt, combat_options=opts)

    def cg(i, wp, pt, opts):
        return Gem(id=f"혼돈젬{i}", kind=GemKind.chaos, willpower_cost=wp, point=pt, combat_options=opts)

    A, ADD, B = CombatStat.attack, CombatStat.additional, CombatStat.boss
    return OptimizeRequest(
        mode=OptimizeMode.point_first,
        cores=default_cores(),
        gems=[
            og(1, 4, 5, [CombatOption(stat=B, level=4), CombatOption(stat=A, level=3)]),
            og(2, 4, 5, [CombatOption(stat=ADD, level=5)]),
            og(3, 3, 4, [CombatOption(stat=B, level=3), CombatOption(stat=ADD, level=2)]),
            og(4, 5, 5, [CombatOption(stat=A, level=4)]),
            og(5, 4, 3, [CombatOption(stat=ADD, level=3)]),
            cg(1, 4, 5, [CombatOption(stat=B, level=5)]),
            cg(2, 4, 5, [CombatOption(stat=ADD, level=4), CombatOption(stat=A, level=2)]),
            cg(3, 3, 4, [CombatOption(stat=B, level=3)]),
            cg(4, 5, 5, [CombatOption(stat=A, level=5)]),
        ],
    )

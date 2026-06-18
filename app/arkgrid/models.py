"""아크그리드 최적화 도메인 모델 (Pydantic).

설계 원칙 (면접 포인트):
- 게임 상수(단계 임계값·보상·옵션 수치)를 코드에 하드코딩하지 않고 '입력/프리셋 데이터'로 받는다.
  → 밸런스 패치로 수치가 바뀌어도 코드를 안 고친다. (데이터 주도 설계)
- 젬을 추상 숫자 하나(value)로 다루지 않고, 실제 게임의 옵션 구조
  (의지력·코어포인트·전투옵션 공격력/추가피해/보스피해)로 모델링한다.
- 모든 입력에 검증(ge/le·유일성 등)을 걸어 잘못된 요청을 솔버에 넣지 않는다.
"""
from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field, model_validator


class GemKind(str, Enum):
    """젬/코어 계열. 젬은 같은 계열 코어에만 장착 가능."""

    order = "order"   # 질서
    chaos = "chaos"   # 혼돈


class CombatStat(str, Enum):
    """젬 부가 옵션 종류.

    딜러 옵션(공격력/추가피해/보스피해)과 서폿 옵션(아군 피해/공격 강화/낙인력)을 모두 지원한다.
    한 캐릭터는 보통 한쪽만 쓰지만, 둘 다 쓰는 유저를 위해 한 모델에 모아둔다.
    """

    # 딜러
    attack = "attack"            # 공격력
    additional = "additional"    # 추가 피해
    boss = "boss"                # 보스 피해
    # 서폿
    ally_damage = "ally_damage"  # 아군 피해 강화
    ally_attack = "ally_attack"  # 아군 공격 강화
    brand = "brand"              # 낙인력


class OptimizeMode(str, Enum):
    """최적화 목표 모드 (aloa.gg 벤치마크).

    - point_first  : 포인트 우선. 코어 단계 보상을 최대화하고, 동률이면 전투스탯으로 가른다.
    - stat_first   : 스탯 우선. 전투스탯을 최대화하고, 동률이면 포인트로 가른다.
    - balanced     : 균형. 단계보상·전투스탯을 가중합으로 동시에 본다.
    """

    point_first = "point_first"
    stat_first = "stat_first"
    balanced = "balanced"


class CombatOption(BaseModel):
    """젬에 붙은 부가 전투옵션 1개. (예: 보스피해 4레벨)"""

    stat: CombatStat
    level: int = Field(ge=1, le=5, description="옵션 레벨 1~5")


class Gem(BaseModel):
    """보유 젬 1개.

    실제 게임 모델:
      - willpower_cost : '필요 의지력'(의지력 효율 옵션이 반영된 최종값). 코어 공급의지력을 나눠 쓴다.
      - point          : '질서/혼돈 포인트'(레벨 1~5). 코어포인트로 합산돼 단계를 발동한다.
      - combat_options : 부가 전투옵션 최대 2개(공격력/추가피해/보스피해).
      - value          : (구버전 호환) 단일 가치. combat_options가 비었을 때만 폴백으로 사용.
    """

    id: str = Field(min_length=1)
    kind: GemKind
    willpower_cost: int = Field(ge=1, le=12, description="필요 의지력(효율 반영 최종값)")
    point: int = Field(ge=0, le=5, description="질서/혼돈 포인트(코어포인트 기여)")
    combat_options: list[CombatOption] = Field(
        default_factory=list, max_length=2, description="부가 전투옵션(최대 2)"
    )
    value: float | None = Field(
        default=None, ge=0, description="(구버전 호환) 단일 DPS 가치. combat_options 우선."
    )


class CoreStage(BaseModel):
    """코어 단계: 코어포인트가 threshold 이상이면 reward 만큼 보상."""

    threshold: int = Field(ge=0)
    reward: float = Field(ge=0, description="이 단계 달성 시 누적 보상(전투효율 가치)")


class Core(BaseModel):
    id: str = Field(min_length=1)
    kind: GemKind
    willpower_capacity: int = Field(ge=0, le=30, description="공급 의지력")
    slots: int = Field(default=4, ge=1, le=4, description="젬 슬롯 수")
    stages: list[CoreStage] = Field(default_factory=list)
    goal_point: int | None = Field(
        default=None, ge=0, le=20, description="이 코어의 목표 코어포인트(달성 여부 표시·옵션 제약)"
    )


class OptimizeRequest(BaseModel):
    gems: list[Gem]
    cores: list[Core]
    mode: OptimizeMode = Field(default=OptimizeMode.point_first)
    # balanced 모드 가중치(점수 가중합). point_first/stat_first는 사전식이라 무시.
    stage_weight: float = Field(default=1.0, ge=0)
    gem_value_weight: float = Field(default=1.0, ge=0)
    # goal_point를 '필수 제약'으로 강제할지. True면 목표 미달 시 INFEASIBLE.
    require_goals: bool = Field(default=False)
    time_limit_sec: float = Field(default=10.0, gt=0, le=60)
    # 현재 배치 (코어id -> 젬id 목록). 주면 '현재 vs 최적' 비교에 사용.
    current_placement: dict[str, list[str]] | None = None

    @model_validator(mode="after")
    def _check(self) -> "OptimizeRequest":
        gem_ids = [g.id for g in self.gems]
        if len(gem_ids) != len(set(gem_ids)):
            dup = sorted({i for i in gem_ids if gem_ids.count(i) > 1})
            raise ValueError(f"젬 id가 중복됩니다: {', '.join(dup)}")
        core_ids = [c.id for c in self.cores]
        if len(core_ids) != len(set(core_ids)):
            dup = sorted({i for i in core_ids if core_ids.count(i) > 1})
            raise ValueError(f"코어 id가 중복됩니다: {', '.join(dup)}")
        return self


class Placement(BaseModel):
    core_id: str
    gem_ids: list[str]
    used_willpower: int
    capacity: int
    total_point: int
    achieved_threshold: int | None      # 달성한 최고 단계의 임계값
    stage_reward: float
    stat_value: float = 0.0              # 이 코어에 배치된 젬들의 전투가치 합
    goal_point: int | None = None        # 코어 목표 포인트
    goal_met: bool | None = None         # 목표 달성 여부


class OptimizeResult(BaseModel):
    status: str                          # OPTIMAL | FEASIBLE | INFEASIBLE ...
    proved_optimal: bool                 # 제한시간 내 '증명된 최적'인지
    objective_value: float               # 최적화된 총 점수(모드 기준)
    total_point_reward: float            # 단계 보상 합
    total_stat_value: float              # 전투가치 합
    placements: list[Placement]
    unused_gem_ids: list[str]
    solve_ms: float
    infeasible_reason: str | None = None  # INFEASIBLE 시 사유(목표 미달 코어 등)


# --- 기능 1: 현재 vs 최적 비교 ---
class CurrentVsBest(BaseModel):
    current_objective: float
    current_point_reward: float
    current_stat_value: float
    current_feasible: bool
    violations: list[str]                # 현재 배치의 제약 위반 설명
    current_placements: list[Placement]
    best: OptimizeResult
    improvement: float                   # best - current (모드 점수 기준)


# --- 기능 2: 여러 모드 동시 비교 ---
class ModeResult(BaseModel):
    mode: OptimizeMode
    label: str                           # 포인트 우선 / 균형 / 스탯 우선
    result: OptimizeResult


class CompareResponse(BaseModel):
    modes: list[ModeResult]


# --- 기능 3: Top-N 차선책 ---
class TopNResponse(BaseModel):
    count: int
    solutions: list[OptimizeResult]      # 목적값 내림차순


# --- 기능 4: 젬 교체 추천(민감도) ---
class SensitivityItem(BaseModel):
    gem_id: str
    in_solution: bool
    marginal_value: float                # 이 젬을 빼면 줄어드는 총 점수(=기여도)


class SensitivityResponse(BaseModel):
    base_objective: float
    items: list[SensitivityItem]         # marginal_value 오름차순(약한 고리부터)
    binding_cores: list[str]             # 의지력/슬롯이 꽉 찬 코어(병목)

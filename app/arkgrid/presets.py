"""아크그리드 게임 상수 프리셋.

출처 종합: 로스트아크 공식 게임가이드 + 커뮤니티 정리본(2026 기준).

구조(오피셜):
  - 코어는 총 6개: 질서 3종(해/달/별) + 혼돈 3종(해/달/별).
    · 질서 코어 = 클래스 고유 효과, 혼돈 코어 = 모든 클래스 공용.
  - 코어마다 젬 슬롯 4개 → 최대 24젬.
  - 의지력은 '코어 단위'로 관리: 한 코어에 장착한 젬들의 '필요 의지력 합' ≤ 코어 '공급 의지력'.
  - 젬은 작은 의지력과 코어포인트(질서/혼돈 포인트 옵션, 1~5)를 가지며, 합산 코어포인트로 단계 발동.
  - 코어 단계 임계: 10/14/17/18/19/20 (누적). 핵심은 10·14·17, 18~20은 덤.

코어 등급별 공급 의지력(공식 게임가이드): 영웅9 / 전설12 / 유물15 / 고대17.
젬 등급별 가공 포인트 총합: 전설(4~15) / 유물(16~18) / 고대(19~20).

⚠️ IS_ESTIMATE:
  - 단계별 효과(reward) 절대 수치와 전투옵션(공/추피/보피) 환산 가치는 공식 미공개라 '추정값'이다.
    UI/응답에서 추정치임을 표시하고, 기본 모드를 point_first(포인트 우선)로 둬 추정 의존을 줄인다.
  - 코어 종류(해/달/별)·클래스마다 실제 효과가 다르므로, 정확 수치가 나오면 이 표만 갈아끼우면 된다.
"""
from app.arkgrid.models import CombatStat, Core, CoreStage, GemKind

# 이 모듈의 reward / combat-value 수치가 추정값임을 알리는 플래그.
IS_ESTIMATE = True

# 등급 -> 코어 공급 의지력 (공식)
GRADE_WILLPOWER: dict[str, int] = {"영웅": 9, "전설": 12, "유물": 15, "고대": 17}

# 등급 -> 활성화되는 단계 임계값 (공식 임계, 누적)
GRADE_STAGES: dict[str, list[int]] = {
    "영웅": [10],
    "전설": [10, 14],
    "유물": [10, 14, 17, 18, 19, 20],
    "고대": [10, 14, 17, 18, 19, 20],
}

# 등급·단계 임계값 -> 누적 보상값(전투효율 가치). ⚠️ 추정값(IS_ESTIMATE).
# 고대는 17p 이상 구간이 유물보다 높게 적용된다(공식 설명 반영).
STAGE_REWARD: dict[str, dict[int, float]] = {
    "영웅": {10: 5.0},
    "전설": {10: 5.0, 14: 9.0},
    "유물": {10: 5.0, 14: 9.0, 17: 14.0, 18: 15.5, 19: 17.0, 20: 19.0},
    "고대": {10: 5.0, 14: 9.0, 17: 16.0, 18: 18.0, 19: 20.0, 20: 22.5},
}

# 젬 종류 -> 기본 필요 의지력 (의지력 효율 옵션 적용 전 기준값, 공식).
#   질서: 안정8/견고9/불변10, 혼돈: 침식8/왜곡9/붕괴10.
GEM_BASE_WILLPOWER: dict[str, int] = {
    "안정": 8, "견고": 9, "불변": 10,
    "침식": 8, "왜곡": 9, "붕괴": 10,
}

# 부가 옵션 종류·레벨(1~5) -> 효율 환산 가치(%). ⚠️ 추정값(IS_ESTIMATE).
# 딜러: 커뮤니티 고점 계산 기준 상대비(추피·보피 ≳ 공격력).
# 서폿: 아군 강화 계열을 동등하게, 낙인력은 보조로 둔 임시 환산표.
COMBAT_VALUE: dict[str, dict[int, float]] = {
    # 딜러
    CombatStat.attack.value:      {1: 0.04, 2: 0.08, 3: 0.12, 4: 0.16, 5: 0.20},
    CombatStat.additional.value:  {1: 0.08, 2: 0.16, 3: 0.24, 4: 0.32, 5: 0.40},
    CombatStat.boss.value:        {1: 0.08, 2: 0.16, 3: 0.24, 4: 0.32, 5: 0.40},
    # 서폿
    CombatStat.ally_damage.value: {1: 0.10, 2: 0.20, 3: 0.30, 4: 0.40, 5: 0.50},
    CombatStat.ally_attack.value: {1: 0.10, 2: 0.20, 3: 0.30, 4: 0.40, 5: 0.50},
    CombatStat.brand.value:       {1: 0.06, 2: 0.12, 3: 0.18, 4: 0.24, 5: 0.30},
}

COMBAT_STAT_LABELS: dict[str, str] = {
    CombatStat.attack.value: "공격력",
    CombatStat.additional.value: "추가 피해",
    CombatStat.boss.value: "보스 피해",
    CombatStat.ally_damage.value: "아군 피해 강화",
    CombatStat.ally_attack.value: "아군 공격 강화",
    CombatStat.brand.value: "낙인력",
}

# 옵션 분류(UI 그룹핑용): 딜러/서폿
COMBAT_STAT_ROLE: dict[str, str] = {
    CombatStat.attack.value: "dealer",
    CombatStat.additional.value: "dealer",
    CombatStat.boss.value: "dealer",
    CombatStat.ally_damage.value: "support",
    CombatStat.ally_attack.value: "support",
    CombatStat.brand.value: "support",
}

# 6개 코어: (계열, 표시이름). 질서=클래스 고유, 혼돈=공용.
CORE_TYPES: list[dict] = [
    {"kind": "order", "name": "질서 - 해"},
    {"kind": "order", "name": "질서 - 달"},
    {"kind": "order", "name": "질서 - 별"},
    {"kind": "chaos", "name": "혼돈 - 해"},
    {"kind": "chaos", "name": "혼돈 - 달"},
    {"kind": "chaos", "name": "혼돈 - 별"},
]

# 젬 종류(가공 타입). 질서/혼돈 각 3종. (기본 의지력은 GEM_BASE_WILLPOWER 참조)
GEM_TYPES: list[dict] = [
    {"kind": "order", "name": "안정", "base_willpower": 8},
    {"kind": "order", "name": "견고", "base_willpower": 9},
    {"kind": "order", "name": "불변", "base_willpower": 10},
    {"kind": "chaos", "name": "침식", "base_willpower": 8},
    {"kind": "chaos", "name": "왜곡", "base_willpower": 9},
    {"kind": "chaos", "name": "붕괴", "base_willpower": 10},
]


def combat_value(stat: str, level: int) -> float:
    """전투옵션 가치 환산. 알 수 없는 조합은 0."""
    return COMBAT_VALUE.get(stat, {}).get(level, 0.0)


def make_core(grade: str, kind: GemKind, label: str) -> Core:
    rewards = STAGE_REWARD[grade]
    return Core(
        id=label,
        kind=kind,
        willpower_capacity=GRADE_WILLPOWER[grade],
        slots=4,
        stages=[CoreStage(threshold=t, reward=rewards[t]) for t in GRADE_STAGES[grade]],
    )


def default_cores(grade: str = "유물") -> list[Core]:
    """기본 탑재: 6개 코어(질서 해/달/별 + 혼돈 해/달/별), 지정 등급."""
    kind_map = {"order": GemKind.order, "chaos": GemKind.chaos}
    return [make_core(grade, kind_map[c["kind"]], c["name"]) for c in CORE_TYPES]

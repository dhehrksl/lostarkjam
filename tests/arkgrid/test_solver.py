"""아크그리드 솔버 테스트.

핵심 검증:
  - 제약 정합성(의지력/슬롯/계열/1코어/포인트→단계)
  - 3모드 사전식 우선순위(포인트 우선 vs 스탯 우선)
  - require_goals 강제와 INFEASIBLE 사유 보고
  - Top-N 단조성, 민감도, 현재 vs 최적
  - 브루트포스 대조로 '증명된 최적'의 최적성 교차검증
  - 엣지케이스(젬 0개, 계열 불일치 무시, 동점)
"""
from __future__ import annotations

import itertools

import pytest

from app.arkgrid.models import (
    CombatOption,
    CombatStat,
    Core,
    CoreStage,
    Gem,
    GemKind,
    OptimizeMode,
    OptimizeRequest,
)
from app.arkgrid.solver import (
    compare_modes,
    current_vs_best,
    gem_stat_value,
    optimize,
    optimize_topn,
    score_assignment,
    sensitivity,
)


def core(id, kind, cap, stages, slots=4, goal=None):
    return Core(
        id=id, kind=kind, willpower_capacity=cap, slots=slots,
        stages=[CoreStage(threshold=t, reward=r) for t, r in stages], goal_point=goal,
    )


def gem(id, kind, wp, pt, opts=None, value=None):
    return Gem(
        id=id, kind=kind, willpower_cost=wp, point=pt,
        combat_options=opts or [], value=value,
    )


ORDER = GemKind.order
CHAOS = GemKind.chaos


# ---------- 기본 동작 ----------
def test_basic_optimize_respects_constraints():
    req = OptimizeRequest(
        cores=[core("질서코어", ORDER, 15, [(10, 5.0), (14, 9.0), (17, 14.0)])],
        gems=[
            gem("g1", ORDER, 4, 5, [CombatOption(stat=CombatStat.boss, level=5)]),
            gem("g2", ORDER, 4, 5, [CombatOption(stat=CombatStat.additional, level=4)]),
            gem("g3", ORDER, 4, 4, [CombatOption(stat=CombatStat.attack, level=3)]),
            gem("g4", ORDER, 3, 3, [CombatOption(stat=CombatStat.attack, level=2)]),
            gem("c1", CHAOS, 4, 5),  # 계열 불일치 → 절대 배치 안 됨
        ],
        mode=OptimizeMode.point_first,
    )
    r = optimize(req)
    assert r.proved_optimal
    p = r.placements[0]
    assert p.used_willpower <= p.capacity           # 의지력 제약
    assert len(p.gem_ids) <= 4                       # 슬롯 제약
    assert "c1" not in p.gem_ids                     # 계열 일치 제약
    assert "c1" in r.unused_gem_ids


def test_gem_stat_value_from_options_and_fallback():
    g = gem("a", ORDER, 4, 5, [CombatOption(stat=CombatStat.boss, level=5)])
    assert gem_stat_value(g) == pytest.approx(0.40)
    g2 = gem("b", ORDER, 4, 5, value=1.23)  # 옵션 없으면 value 폴백
    assert gem_stat_value(g2) == pytest.approx(1.23)


def test_each_gem_assigned_at_most_once():
    req = OptimizeRequest(
        cores=[
            core("질서1", ORDER, 15, [(10, 5.0)]),
            core("질서2", ORDER, 15, [(10, 5.0)]),
        ],
        gems=[gem(f"g{i}", ORDER, 4, 5) for i in range(3)],
    )
    r = optimize(req)
    placed = [gid for p in r.placements for gid in p.gem_ids]
    assert len(placed) == len(set(placed))           # 중복 배치 없음


# ---------- 모드 사전식 우선순위 ----------
def test_point_first_vs_stat_first_diverge():
    """포인트는 낮지만 스탯이 높은 젬 vs 포인트는 높지만 스탯 0인 젬 → 모드별로 선택이 갈린다."""
    req = OptimizeRequest(
        cores=[core("코어", ORDER, 5, [(5, 100.0)])],  # 의지력 5라 젬 1개만, 임계 5
        gems=[
            gem("highpoint", ORDER, 5, 5, []),                                   # 단계 5 발동, 스탯 0
            gem("highstat", ORDER, 5, 1, [CombatOption(stat=CombatStat.boss, level=5)]),  # 스탯↑, 단계 미달
        ],
        time_limit_sec=5,
    )
    pf = optimize(req.model_copy(update={"mode": OptimizeMode.point_first}))
    sf = optimize(req.model_copy(update={"mode": OptimizeMode.stat_first}))
    assert pf.placements[0].gem_ids == ["highpoint"]
    assert sf.placements[0].gem_ids == ["highstat"]


def test_compare_modes_returns_three():
    req = _sample_req()
    cmp = compare_modes(req)
    assert [m.mode for m in cmp.modes] == [
        OptimizeMode.point_first, OptimizeMode.balanced, OptimizeMode.stat_first
    ]
    assert all(m.result.proved_optimal for m in cmp.modes)


# ---------- 목표 포인트 ----------
def test_require_goals_infeasible_reports_reason():
    req = OptimizeRequest(
        cores=[core("코어", ORDER, 15, [(10, 5.0), (20, 20.0)], goal=20)],
        gems=[gem(f"g{i}", ORDER, 4, 4) for i in range(4)],  # 최대 16p < 목표 20
        require_goals=True,
    )
    r = optimize(req)
    assert r.status == "INFEASIBLE"
    assert not r.proved_optimal
    assert r.infeasible_reason and "목표" in r.infeasible_reason


def test_goal_met_flag_reported():
    req = OptimizeRequest(
        cores=[core("코어", ORDER, 15, [(10, 5.0)], goal=10)],
        gems=[gem(f"g{i}", ORDER, 3, 5) for i in range(4)],
    )
    r = optimize(req)
    p = r.placements[0]
    assert p.goal_point == 10
    assert p.goal_met is True


# ---------- Top-N / 민감도 / 현재vs최적 ----------
def test_topn_monotonic_nonincreasing():
    req = _sample_req()
    tn = optimize_topn(req, 5)
    vals = [s.objective_value for s in tn.solutions]
    assert vals == sorted(vals, reverse=True)


def test_sensitivity_unused_zero_marginal():
    req = _sample_req()
    s = sensitivity(req)
    for it in s.items:
        if not it.in_solution:
            assert it.marginal_value == 0.0


def test_current_vs_best_improvement_nonnegative():
    req = _sample_req()
    req = req.model_copy(update={"current_placement": {}})  # 아무것도 안 낀 현재
    cvb = current_vs_best(req)
    assert cvb.improvement >= 0
    assert cvb.best.objective_value >= cvb.current_objective


def test_score_assignment_detects_violations():
    req = OptimizeRequest(
        cores=[core("코어", ORDER, 8, [(10, 5.0)])],
        gems=[gem("g1", ORDER, 5, 5), gem("g2", ORDER, 5, 5)],
    )
    # 의지력 5+5=10 > 8 → 위반
    obj, rw, st, feasible, violations, _ = score_assignment(req, {"코어": ["g1", "g2"]})
    assert not feasible
    assert any("의지력" in v for v in violations)


# ---------- 엣지케이스 ----------
def test_no_gems_is_feasible_empty():
    req = OptimizeRequest(cores=[core("코어", ORDER, 15, [(10, 5.0)])], gems=[])
    r = optimize(req)
    assert r.proved_optimal
    assert r.total_point_reward == 0.0
    assert all(p.gem_ids == [] for p in r.placements)


def test_duplicate_gem_id_rejected():
    with pytest.raises(ValueError):
        OptimizeRequest(
            cores=[core("코어", ORDER, 15, [(10, 5.0)])],
            gems=[gem("dup", ORDER, 4, 5), gem("dup", ORDER, 4, 5)],
        )


# ---------- 브루트포스 최적성 교차검증 ----------
def _brute_force_best(req: OptimizeRequest) -> float:
    """작은 입력에 대해 모든 배치를 완전탐색해 헤드라인 최적값을 구한다."""
    gems, cores = req.gems, req.cores
    best = 0.0
    # 각 젬을 (미배치) 또는 (계열 맞는 코어 중 하나)에 둔다.
    choices = []
    for g in gems:
        opts = [None] + [ci for ci, c in enumerate(cores) if c.kind == g.kind]
        choices.append(opts)
    for combo in itertools.product(*choices):
        assignment: dict[str, list[str]] = {c.id: [] for c in cores}
        for gi, ci in enumerate(combo):
            if ci is not None:
                assignment[cores[ci].id].append(gems[gi].id)
        obj, _, _, feasible, _, _ = score_assignment(req, assignment)
        if feasible:
            best = max(best, obj)
    return best


def test_matches_brute_force_small():
    req = OptimizeRequest(
        cores=[
            core("질서", ORDER, 12, [(10, 5.0), (14, 9.0)]),
            core("혼돈", CHAOS, 12, [(10, 5.0), (14, 9.0)]),
        ],
        gems=[
            gem("o1", ORDER, 4, 5, [CombatOption(stat=CombatStat.boss, level=4)]),
            gem("o2", ORDER, 4, 5, [CombatOption(stat=CombatStat.attack, level=3)]),
            gem("o3", ORDER, 5, 4, [CombatOption(stat=CombatStat.additional, level=2)]),
            gem("c1", CHAOS, 4, 5, [CombatOption(stat=CombatStat.boss, level=5)]),
            gem("c2", CHAOS, 5, 5, [CombatOption(stat=CombatStat.attack, level=4)]),
        ],
        # balanced(sw=gw=1)는 목적이 '합'이라 합을 최대화하는 브루트포스와 1:1 대조 가능.
        mode=OptimizeMode.balanced,
    )
    r = optimize(req)
    assert r.proved_optimal
    assert r.objective_value == pytest.approx(_brute_force_best(req), abs=1e-6)


def _sample_req() -> OptimizeRequest:
    return OptimizeRequest(
        cores=[
            core("질서코어", ORDER, 15, [(10, 5.0), (14, 9.0), (17, 14.0)]),
            core("혼돈코어", CHAOS, 15, [(10, 5.0), (14, 9.0), (17, 14.0)]),
        ],
        gems=[
            gem("o1", ORDER, 4, 5, [CombatOption(stat=CombatStat.boss, level=4)]),
            gem("o2", ORDER, 4, 5, [CombatOption(stat=CombatStat.additional, level=5)]),
            gem("o3", ORDER, 4, 4, [CombatOption(stat=CombatStat.attack, level=3)]),
            gem("o4", ORDER, 3, 3, [CombatOption(stat=CombatStat.additional, level=2)]),
            gem("c1", CHAOS, 4, 5, [CombatOption(stat=CombatStat.boss, level=5)]),
            gem("c2", CHAOS, 4, 5, [CombatOption(stat=CombatStat.additional, level=4)]),
            gem("c3", CHAOS, 4, 4, [CombatOption(stat=CombatStat.attack, level=3)]),
        ],
    )

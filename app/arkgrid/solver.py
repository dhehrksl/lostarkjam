"""아크그리드 젬 배치 최적화 솔버 (OR-Tools CP-SAT) + 분석 기능.

기본 문제 (정수 제약 최적화):
  변수 x[g,c]∈{0,1} : 젬 g 를 코어 c 에 배치
  제약 (1)젬 1코어 (2)슬롯 (3)의지력 용량 (4)계열일치 (5)코어포인트=Σpoint
       (6)단계 reification (7)require_goals 시 코어포인트≥goal_point
  점수 두 갈래로 분리:
    · point_reward : Σ 코어 단계 누적보상  (코어포인트 임계 달성)
    · stat_value   : Σ 배치 젬 전투가치(공격력/추가피해/보스피해 환산)

3모드(목적함수):
  - point_first : 포인트 우선. (point_reward 최대화, 동률은 stat_value로 가름 — 사전식)
  - stat_first  : 스탯 우선.  (stat_value 최대화, 동률은 point_reward로 가름 — 사전식)
  - balanced    : 균형.       (stage_weight·point_reward + gem_value_weight·stat_value 가중합)
  사전식은 한 목적함수 안에서 큰 배수(big-M)로 1순위를 압도시켜 구현한다(단일 solve).

추가 분석:
  - 현재 vs 최적 비교 (score_assignment / current_vs_best)
  - 여러 모드 동시 비교 (compare_modes)
  - Top-N 차선책 (optimize_topn, no-good cut)
  - 젬 교체 추천=민감도 (sensitivity, 젬별 한계기여도)

부동소수 보상/가치는 정수 솔버를 위해 SCALE 배 정수화한다.
"""
from __future__ import annotations

from ortools.sat.python import cp_model

from app.arkgrid.models import (
    CompareResponse,
    Core,
    CurrentVsBest,
    Gem,
    ModeResult,
    OptimizeMode,
    OptimizeRequest,
    OptimizeResult,
    Placement,
    SensitivityItem,
    SensitivityResponse,
    TopNResponse,
)
from app.arkgrid.presets import combat_value

SCALE = 1000

MODE_LABELS = {
    OptimizeMode.point_first: "포인트 우선",
    OptimizeMode.stat_first: "스탯 우선",
    OptimizeMode.balanced: "균형",
}


def gem_stat_value(gem: Gem) -> float:
    """젬의 전투가치. 전투옵션이 있으면 환산합, 없으면 구버전 value로 폴백."""
    if gem.combat_options:
        return round(sum(combat_value(o.stat.value, o.level) for o in gem.combat_options), 4)
    return float(gem.value or 0.0)


def _stage_reward(core: Core, total_point: int) -> tuple[int | None, float]:
    """코어포인트로 달성 단계와 누적 보상을 구한다."""
    achieved, reward = None, 0.0
    for st in sorted(core.stages, key=lambda s: s.threshold):
        if total_point >= st.threshold:
            achieved, reward = st.threshold, st.reward
    return achieved, reward


def _build_model(req: OptimizeRequest):
    """CP-SAT 모델·결정변수·점수식을 만든다. (optimize/topn/sensitivity 공용)

    반환: (model, x, point_expr, stat_expr, ub_point, ub_stat)
      point_expr/stat_expr : SCALE배 정수화된 점수 선형식
      ub_point/ub_stat     : 각 식의 정수 상한(사전식 big-M 산정용)
    """
    model = cp_model.CpModel()
    gems, cores = req.gems, req.cores

    # 젬은 계열(질서/혼돈)이 맞는 코어에만 장착 가능.
    x: dict[tuple[int, int], cp_model.IntVar] = {}
    for gi, gem in enumerate(gems):
        for ci, core in enumerate(cores):
            if gem.kind == core.kind:
                x[(gi, ci)] = model.new_bool_var(f"x_{gi}_{ci}")

    for gi in range(len(gems)):
        gem_vars = [x[(gi, ci)] for ci in range(len(cores)) if (gi, ci) in x]
        if gem_vars:
            model.add(sum(gem_vars) <= 1)

    point_terms, stat_terms = [], []
    ub_point, ub_stat = 0, 0
    for ci, core in enumerate(cores):
        members = [(gi, x[(gi, ci)]) for gi in range(len(gems)) if (gi, ci) in x]
        if members:
            # 슬롯 수(보통 4개)
            model.add(sum(v for _, v in members) <= core.slots)
            # 코어 단위 의지력: 장착 젬들의 필요의지력 합 ≤ 코어 공급의지력
            model.add(
                sum(gems[gi].willpower_cost * v for gi, v in members)
                <= core.willpower_capacity
            )
        max_point = sum(gems[gi].point for gi, _ in members)
        p = model.new_int_var(0, max(0, max_point), f"p_{ci}")
        model.add(p == sum(gems[gi].point * v for gi, v in members))

        # require_goals: 목표 코어포인트를 강제(미달 시 INFEASIBLE).
        if req.require_goals and core.goal_point:
            model.add(p >= core.goal_point)

        prev_reward = 0.0
        for k, stage in enumerate(sorted(core.stages, key=lambda s: s.threshold)):
            reached = model.new_bool_var(f"s_{ci}_{k}")
            model.add(p >= stage.threshold).only_enforce_if(reached)
            model.add(p < stage.threshold).only_enforce_if(reached.negated())
            delta = int(round((stage.reward - prev_reward) * SCALE))
            point_terms.append(delta * reached)
            ub_point += max(0, delta)
            prev_reward = stage.reward

        for gi, v in members:
            sv = int(round(gem_stat_value(gems[gi]) * SCALE))
            stat_terms.append(sv * v)
            ub_stat += max(0, sv)

    point_expr = sum(point_terms) if point_terms else 0
    stat_expr = sum(stat_terms) if stat_terms else 0
    return model, x, point_expr, stat_expr, ub_point, ub_stat


def _set_objective(model, mode, sw, gw, point_expr, stat_expr, ub_point, ub_stat):
    """모드별 목적함수 설정. 사전식은 big-M으로 단일 식 안에 인코딩."""
    if mode == OptimizeMode.point_first:
        big = ub_stat + 1            # 포인트 1단위가 스탯 전체를 압도
        model.maximize(point_expr * big + stat_expr)
    elif mode == OptimizeMode.stat_first:
        big = ub_point + 1
        model.maximize(stat_expr * big + point_expr)
    else:  # balanced
        cw_p = int(round(sw * SCALE))
        cw_s = int(round(gw * SCALE))
        model.maximize(point_expr * cw_p + stat_expr * cw_s)


def _extract(req: OptimizeRequest, solver: cp_model.CpSolver, x, status) -> OptimizeResult:
    gems, cores = req.gems, req.cores
    status_name = solver.status_name(status)
    proved = status == cp_model.OPTIMAL
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        reason = None
        if status == cp_model.INFEASIBLE and req.require_goals:
            goals = [f"{c.id}≥{c.goal_point}p" for c in cores if c.goal_point]
            reason = (
                "목표 코어포인트를 모두 만족하는 배치가 없습니다. "
                f"목표: {', '.join(goals)}. 젬이 부족하거나 의지력/슬롯이 모자랍니다."
                if goals else "제약을 만족하는 배치가 없습니다."
            )
        return OptimizeResult(
            status=status_name, proved_optimal=False, objective_value=0.0,
            total_point_reward=0.0, total_stat_value=0.0, placements=[],
            unused_gem_ids=[g.id for g in gems],
            solve_ms=round(solver.wall_time * 1000, 1), infeasible_reason=reason,
        )

    placements, used = [], set()
    total_reward, total_stat = 0.0, 0.0
    for ci, core in enumerate(cores):
        assigned = [
            gi for gi in range(len(gems))
            if (gi, ci) in x and solver.value(x[(gi, ci)]) == 1
        ]
        used.update(assigned)
        total_point = sum(gems[gi].point for gi in assigned)
        achieved, reward = _stage_reward(core, total_point)
        stat_v = round(sum(gem_stat_value(gems[gi]) for gi in assigned), 4)
        total_reward += reward
        total_stat += stat_v
        goal_met = (total_point >= core.goal_point) if core.goal_point else None
        placements.append(Placement(
            core_id=core.id, gem_ids=[gems[gi].id for gi in assigned],
            used_willpower=sum(gems[gi].willpower_cost for gi in assigned),
            capacity=core.willpower_capacity, total_point=total_point,
            achieved_threshold=achieved, stage_reward=reward, stat_value=stat_v,
            goal_point=core.goal_point, goal_met=goal_met,
        ))
    return OptimizeResult(
        status=status_name, proved_optimal=proved,
        objective_value=round(total_reward + total_stat, 3),
        total_point_reward=round(total_reward, 3),
        total_stat_value=round(total_stat, 4),
        placements=placements,
        unused_gem_ids=[gems[gi].id for gi in range(len(gems)) if gi not in used],
        solve_ms=round(solver.wall_time * 1000, 1),
    )


def optimize(req: OptimizeRequest) -> OptimizeResult:
    model, x, pe, se, ubp, ubs = _build_model(req)
    _set_objective(model, req.mode, req.stage_weight, req.gem_value_weight, pe, se, ubp, ubs)
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = req.time_limit_sec
    status = solver.solve(model)
    return _extract(req, solver, x, status)


# ---------- 기능 1: 현재 vs 최적 ----------
def score_assignment(
    req: OptimizeRequest, assignment: dict[str, list[str]]
) -> tuple[float, float, float, bool, list[str], list[Placement]]:
    """주어진 배치의 점수(헤드라인/포인트/스탯)와 제약 위반을 계산한다."""
    gem_by_id = {g.id: g for g in req.gems}
    feasible, violations, placements = True, [], []
    total_reward, total_stat = 0.0, 0.0
    seen: set[str] = set()

    for core in req.cores:
        gids = assignment.get(core.id, [])
        members: list[Gem] = []
        for gid in gids:
            g = gem_by_id.get(gid)
            if g is None:
                violations.append(f"{core.id}: 알 수 없는 젬 '{gid}'")
                feasible = False
                continue
            if gid in seen:
                violations.append(f"젬 '{gid}'이(가) 중복 배치됨")
                feasible = False
            seen.add(gid)
            members.append(g)

        if len(members) > core.slots:
            violations.append(f"{core.id}: 슬롯 초과({len(members)}>{core.slots})")
            feasible = False
        if any(g.kind != core.kind for g in members):
            violations.append(f"{core.id}: 계열 불일치 젬 포함")
            feasible = False
        wp = sum(g.willpower_cost for g in members)
        if wp > core.willpower_capacity:
            violations.append(f"{core.id}: 의지력 초과({wp}>{core.willpower_capacity})")
            feasible = False

        total_point = sum(g.point for g in members)
        achieved, reward = _stage_reward(core, total_point)
        stat_v = round(sum(gem_stat_value(g) for g in members), 4)
        total_reward += reward
        total_stat += stat_v
        goal_met = (total_point >= core.goal_point) if core.goal_point else None
        placements.append(Placement(
            core_id=core.id, gem_ids=[g.id for g in members], used_willpower=wp,
            capacity=core.willpower_capacity, total_point=total_point,
            achieved_threshold=achieved, stage_reward=reward, stat_value=stat_v,
            goal_point=core.goal_point, goal_met=goal_met,
        ))
    headline = round(total_reward + total_stat, 3)
    return headline, round(total_reward, 3), round(total_stat, 4), feasible, violations, placements


def current_vs_best(req: OptimizeRequest) -> CurrentVsBest:
    assignment = req.current_placement or {}
    cur_obj, cur_rw, cur_st, feasible, violations, cur_pl = score_assignment(req, assignment)
    best = optimize(req)
    return CurrentVsBest(
        current_objective=cur_obj, current_point_reward=cur_rw, current_stat_value=cur_st,
        current_feasible=feasible, violations=violations, current_placements=cur_pl,
        best=best, improvement=round(best.objective_value - cur_obj, 3),
    )


# ---------- 기능 2: 여러 모드 동시 비교 ----------
def compare_modes(req: OptimizeRequest) -> CompareResponse:
    out = []
    for mode in (OptimizeMode.point_first, OptimizeMode.balanced, OptimizeMode.stat_first):
        sub = req.model_copy(update={"mode": mode})
        out.append(ModeResult(mode=mode, label=MODE_LABELS[mode], result=optimize(sub)))
    return CompareResponse(modes=out)


# ---------- 기능 3: Top-N 차선책 ----------
def optimize_topn(req: OptimizeRequest, n: int = 5) -> TopNResponse:
    """no-good cut으로 서로 다른 상위 N개 해를 열거한다."""
    model, x, pe, se, ubp, ubs = _build_model(req)
    _set_objective(model, req.mode, req.stage_weight, req.gem_value_weight, pe, se, ubp, ubs)
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = req.time_limit_sec
    solutions: list[OptimizeResult] = []

    for _ in range(n):
        status = solver.solve(model)
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            break
        solutions.append(_extract(req, solver, x, status))
        # 방금 해를 금지: 변수 중 최소 하나는 뒤집혀야 함 (no-good)
        ones = [v for v in x.values() if solver.value(v) == 1]
        zeros = [v for v in x.values() if solver.value(v) == 0]
        if not ones and not zeros:
            break
        model.add(sum(1 - v for v in ones) + sum(zeros) >= 1)
    return TopNResponse(count=len(solutions), solutions=solutions)


# ---------- 기능 4: 젬 교체 추천(민감도) ----------
def sensitivity(req: OptimizeRequest) -> SensitivityResponse:
    """각 젬의 한계기여도(빼면 줄어드는 헤드라인 점수)와 병목 코어를 계산한다."""
    base = optimize(req)
    base_obj = base.objective_value
    used_ids = {gid for p in base.placements for gid in p.gem_ids}

    items: list[SensitivityItem] = []
    for gem in req.gems:
        if gem.id not in used_ids:
            marginal = 0.0  # 미사용 젬은 빼도 변화 없음
        else:
            sub = req.model_copy(
                update={"gems": [g for g in req.gems if g.id != gem.id]}
            )
            without = optimize(sub)
            marginal = round(base_obj - without.objective_value, 3)
        items.append(SensitivityItem(
            gem_id=gem.id, in_solution=gem.id in used_ids, marginal_value=marginal
        ))

    items.sort(key=lambda it: (it.in_solution, it.marginal_value))

    # 병목: 의지력 꽉 찼거나 슬롯 꽉 찬 코어
    binding = []
    for p in base.placements:
        core = next((c for c in req.cores if c.id == p.core_id), None)
        if core is None:
            continue
        if p.used_willpower >= core.willpower_capacity and p.gem_ids:
            binding.append(f"{p.core_id}(의지력 만석)")
        elif len(p.gem_ids) >= core.slots:
            binding.append(f"{p.core_id}(슬롯 만석)")
    return SensitivityResponse(base_objective=base_obj, items=items, binding_cores=binding)

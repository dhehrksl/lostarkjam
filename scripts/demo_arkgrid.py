"""아크그리드 솔버 데모 + 정확성 검증.

핵심: CP-SAT 결과를 '브루트포스 전수탐색'의 최적해와 대조해
      솔버가 진짜 최적해를 내는지 증명한다. (면접에서 "검증했냐?"에 답할 근거)

실행:  python -m scripts.demo_arkgrid
"""
from __future__ import annotations

from itertools import product

from app.arkgrid.models import (
    Core,
    CoreStage,
    Gem,
    GemKind,
    OptimizeMode,
    OptimizeRequest,
)
from app.arkgrid.solver import optimize


def sample_request() -> OptimizeRequest:
    """질서 코어 1 + 혼돈 코어 1, 젬 7개짜리 샘플."""
    stages = [
        CoreStage(threshold=10, reward=5.0),
        CoreStage(threshold=14, reward=9.0),
        CoreStage(threshold=17, reward=14.0),
    ]
    cores = [
        Core(id="질서코어", kind=GemKind.order, willpower_capacity=15, slots=4, stages=stages),
        Core(id="혼돈코어", kind=GemKind.chaos, willpower_capacity=14, slots=4, stages=stages),
    ]
    gems = [
        Gem(id="O1", kind=GemKind.order, willpower_cost=5, point=4, value=1.2),
        Gem(id="O2", kind=GemKind.order, willpower_cost=4, point=5, value=0.9),
        Gem(id="O3", kind=GemKind.order, willpower_cost=6, point=5, value=1.5),
        Gem(id="O4", kind=GemKind.order, willpower_cost=3, point=3, value=0.4),
        Gem(id="C1", kind=GemKind.chaos, willpower_cost=5, point=5, value=1.1),
        Gem(id="C2", kind=GemKind.chaos, willpower_cost=4, point=4, value=0.8),
        Gem(id="C3", kind=GemKind.chaos, willpower_cost=7, point=5, value=1.6),
    ]
    # balanced 모드: 목적이 (단계보상 + 전투가치)의 가중합이라 브루트포스(합 최대)와 1:1 대조 가능.
    # point_first/stat_first는 '사전식'이라 합 기준 브루트포스와 다를 수 있어 검증엔 balanced를 쓴다.
    return OptimizeRequest(gems=gems, cores=cores, mode=OptimizeMode.balanced)


def brute_force_best(req: OptimizeRequest) -> float:
    """전수탐색 최적값. 각 젬을 (장착 안 함 | 계열 맞는 코어)에 배정하는 모든 조합 평가."""
    gems, cores = req.gems, req.cores
    choices = [
        [None] + [ci for ci, c in enumerate(cores) if c.kind == g.kind] for g in gems
    ]
    best = 0.0
    for combo in product(*choices):
        # 코어별 배정 모으기
        by_core: dict[int, list[int]] = {ci: [] for ci in range(len(cores))}
        for gi, ci in enumerate(combo):
            if ci is not None:
                by_core[ci].append(gi)

        feasible = True
        obj = 0.0
        for ci, core in enumerate(cores):
            members = by_core[ci]
            if len(members) > core.slots:
                feasible = False
                break
            # 코어 단위 의지력 합 제한
            if sum(gems[gi].willpower_cost for gi in members) > core.willpower_capacity:
                feasible = False
                break
            total_point = sum(gems[gi].point for gi in members)
            stage_reward = 0.0
            for st in sorted(core.stages, key=lambda s: s.threshold):
                if total_point >= st.threshold:
                    stage_reward = st.reward
            obj += stage_reward * req.stage_weight
            obj += sum(gems[gi].value for gi in members) * req.gem_value_weight
        if feasible and obj > best:
            best = obj
    return round(best, 3)


def main() -> None:
    req = sample_request()
    result = optimize(req)

    print(f"상태: {result.status} | 목적값: {result.objective_value} | {result.solve_ms}ms")
    for p in result.placements:
        gems = ", ".join(p.gem_ids) or "(없음)"
        stage = f"{p.achieved_threshold}단계(보상 {p.stage_reward})" if p.achieved_threshold else "단계 미달"
        print(
            f"  [{p.core_id}] 젬: {gems} | 의지력 {p.used_willpower}/{p.capacity} "
            f"| 포인트 {p.total_point} | {stage}"
        )
    print(f"  미사용 젬: {result.unused_gem_ids or '(없음)'}")

    # --- 정확성 검증: 전수탐색과 대조 ---
    bf = brute_force_best(req)
    ok = abs(bf - result.objective_value) < 1e-6
    print(f"\n[검증] 브루트포스 최적값={bf} / 솔버={result.objective_value} -> {'일치 OK' if ok else '불일치 FAIL'}")
    if not ok:
        raise SystemExit("솔버가 최적해를 못 찾음!")


if __name__ == "__main__":
    main()

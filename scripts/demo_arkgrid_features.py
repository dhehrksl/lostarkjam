"""아크그리드 추가 기능 4종 데모 + 검증.

실행:  python -m scripts.demo_arkgrid_features
"""
from __future__ import annotations

from app.arkgrid.solver import (
    compare_modes,
    current_vs_best,
    optimize_topn,
    sensitivity,
)
from scripts.demo_arkgrid import sample_request


def main() -> None:
    req = sample_request()

    # 기능1: 현재 vs 최적 (일부러 비효율적인 현재 배치를 줌)
    req.current_placement = {"질서코어": ["O4"], "혼돈코어": ["C2"]}
    cvb = current_vs_best(req)
    print("=== 기능1: 현재 vs 최적 ===")
    print(f"  현재 목적값 {cvb.current_objective} (feasible={cvb.current_feasible}) "
          f"-> 최적 {cvb.best.objective_value} | 개선폭 +{cvb.improvement}")
    assert cvb.improvement >= 0, "최적이 현재보다 나빠질 수 없음"

    # 기능2: 여러 모드 비교 (포인트 우선 / 균형 / 스탯 우선)
    print("=== 기능2: 모드 비교 ===")
    cmp = compare_modes(req)
    for m in cmp.modes:
        print(f"  {m.label:8s} -> 단계보상 {m.result.total_point_reward} "
              f"· 전투가치 {m.result.total_stat_value:.2f}% · 종합 {m.result.objective_value}")
    assert len(cmp.modes) == 3

    # 기능3: Top-N
    print("=== 기능3: Top-N 차선책 ===")
    topn = optimize_topn(req, n=5)
    objs = [s.objective_value for s in topn.solutions]
    print(f"  {topn.count}개 해: {objs}")
    assert objs == sorted(objs, reverse=True), "목적값 내림차순이어야 함"
    # 서로 다른 배치인지(배치 시그니처 중복 없음)
    sigs = [
        tuple(sorted((p.core_id, tuple(sorted(p.gem_ids))) for p in s.placements))
        for s in topn.solutions
    ]
    assert len(sigs) == len(set(sigs)), "Top-N 해는 서로 달라야 함"
    print("  검증: 내림차순 OK, 중복 없음 OK")

    # 기능4: 민감도(교체 추천)
    print("=== 기능4: 젬 교체 추천(민감도) ===")
    sens = sensitivity(req)
    print(f"  기준 목적값 {sens.base_objective} | 병목: {sens.binding_cores or '(없음)'}")
    for it in sens.items:
        tag = "사용" if it.in_solution else "미사용"
        print(f"    {it.gem_id:4s}[{tag}] 한계기여도 {it.marginal_value}")
    # 미사용 젬의 한계기여도는 0이어야 함
    for it in sens.items:
        if not it.in_solution:
            assert it.marginal_value == 0.0

    print("\n[전체 검증 통과]")


if __name__ == "__main__":
    main()

"""コア（C-004〜C-007）のテスト（TR-007〜TR-014）。"""

from __future__ import annotations

import pytest

from ripple_cov.core.analysis import analyze
from ripple_cov.core.coverage import CoverageResult, compute_coverage, index_coverage
from ripple_cov.core.risk import Candidate, compute_terms, rank_candidates
from ripple_cov.core.seed import find_seeds
from ripple_cov.core.trace import fan_in_counts, trace_callers
from ripple_cov.ir import (
    ChangeRange,
    Confidence,
    DependencyEdge,
    EdgesMode,
    EdgeType,
    LineCoverage,
    SymbolKind,
    SymbolNode,
)


def _sym(file: str, name: str, start: int, end: int) -> SymbolNode:
    return SymbolNode(f"{file}::{name}", file, name, SymbolKind.FUNCTION, start, end)


def _edge(src: str, dst: str, confidence: Confidence = Confidence.DIRECT) -> DependencyEdge:
    return DependencyEdge(src, dst, EdgeType.CALL, confidence)


# --- TR-007: Seed 特定 ------------------------------------------------------


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        (10, 10, True),  # 先頭
        (15, 15, True),  # 途中
        (20, 20, True),  # 末尾
        (8, 10, True),  # 範囲が先頭に重なる
        (20, 25, True),  # 範囲が末尾に重なる
        (1, 100, True),  # 全体を含む
        (9, 9, False),  # 直前
        (21, 21, False),  # 直後
    ],
)
def test_seed_boundaries(start: int, end: int, expected: bool) -> None:
    symbols = [_sym("a.py", "f", 10, 20)]
    seeds = find_seeds([ChangeRange("a.py", start, end)], symbols)
    assert (seeds == ["a.py::f"]) is expected


def test_seed_ignores_other_files_and_returns_sorted_unique_ids() -> None:
    symbols = [_sym("a.py", "outer", 1, 30), _sym("a.py", "outer.inner", 5, 10), _sym("b.py", "g", 1, 5)]
    changes = [ChangeRange("a.py", 6, 6), ChangeRange("a.py", 7, 8), ChangeRange("c.py", 1, 1)]
    assert find_seeds(changes, symbols) == ["a.py::outer", "a.py::outer.inner"]


def test_change_outside_any_function_gives_no_seed() -> None:
    assert find_seeds([ChangeRange("a.py", 1, 2)], [_sym("a.py", "f", 5, 9)]) == []


# --- TR-008〜TR-011: 逆辺探索 ----------------------------------------------


def test_chain_distance_and_call_direction_paths() -> None:
    edges = [_edge("A", "B"), _edge("B", "C")]  # A が B を、B が C を呼ぶ
    result = trace_callers(["C"], edges, EdgesMode.ALL, max_depth=5)
    assert {k: (v.d, v.path) for k, v in result.reached.items()} == {
        "C": (0, ("C",)),
        "B": (1, ("B", "C")),
        "A": (2, ("A", "B", "C")),
    }
    assert result.truncated is False


def test_recursion_and_mutual_recursion_terminate() -> None:
    edges = [_edge("A", "A"), _edge("A", "B"), _edge("B", "A")]
    result = trace_callers(["A"], edges, EdgesMode.ALL, max_depth=5)
    assert {k: v.d for k, v in result.reached.items()} == {"A": 0, "B": 1}


def test_max_depth_truncates_and_reports_it() -> None:
    edges = [_edge("A", "B"), _edge("B", "C")]
    cut = trace_callers(["C"], edges, EdgesMode.ALL, max_depth=1)
    assert set(cut.reached) == {"C", "B"}
    assert cut.truncated is True
    exact = trace_callers(["C"], edges, EdgesMode.ALL, max_depth=2)
    assert set(exact.reached) == {"C", "B", "A"}
    assert exact.truncated is False


def test_not_truncated_when_no_callers_remain_at_the_limit() -> None:
    result = trace_callers(["C"], [_edge("B", "C")], EdgesMode.ALL, max_depth=1)
    assert set(result.reached) == {"C", "B"}
    assert result.truncated is False


def test_equal_distance_picks_first_by_id_deterministically() -> None:
    edges = [_edge("X", "B"), _edge("X", "A"), _edge("B", "D"), _edge("A", "D")]
    first = trace_callers(["D"], edges, EdgesMode.ALL, max_depth=5)
    second = trace_callers(["D"], list(reversed(edges)), EdgesMode.ALL, max_depth=5)
    assert first.reached["X"].path == ("X", "A", "D")
    assert first == second


def test_edges_mode_direct_ignores_heuristic_edges() -> None:
    edges = [_edge("A", "B"), _edge("B", "C", Confidence.HEURISTIC)]
    direct = trace_callers(["C"], edges, EdgesMode.DIRECT, max_depth=5)
    assert set(direct.reached) == {"C"}
    everything = trace_callers(["C"], edges, EdgesMode.ALL, max_depth=5)
    assert everything.reached["B"].path_confidence is Confidence.HEURISTIC
    assert everything.reached["A"].path_confidence is Confidence.HEURISTIC  # 経路に heuristic が含まれる
    assert everything.reached["C"].path_confidence is Confidence.DIRECT


def test_fan_in_counts_distinct_callers_without_self_recursion() -> None:
    edges = [
        _edge("A", "C"),
        _edge("A", "C", Confidence.HEURISTIC),
        _edge("B", "C", Confidence.HEURISTIC),
        _edge("C", "C"),
    ]
    assert fan_in_counts(edges, EdgesMode.ALL) == {"C": 2}
    assert fan_in_counts(edges, EdgesMode.DIRECT) == {"C": 1}


# --- TR-012: カバー率 -------------------------------------------------------


def test_coverage_ignores_unmeasured_lines_and_lines_outside_function() -> None:
    index = index_coverage(
        [
            LineCoverage("a.py", 9, 5),  # 関数の外
            LineCoverage("a.py", 10, 1),
            LineCoverage("a.py", 11, 0),
            LineCoverage("a.py", 12, 3),
            LineCoverage("a.py", 15, None),  # 未計測は分母に含めない
            LineCoverage("a.py", 21, 1),  # 関数の外
        ]
    )
    result = compute_coverage(_sym("a.py", "f", 10, 20), index)
    assert result == CoverageResult(cov=2 / 3, cov_unknown=False, executable_lines=3, covered_lines=2)


def test_coverage_unknown_when_file_missing_or_no_executable_lines() -> None:
    index = index_coverage([LineCoverage("a.py", 50, 1), LineCoverage("a.py", 11, None)])
    in_report = compute_coverage(_sym("a.py", "f", 10, 20), index)
    no_file = compute_coverage(_sym("b.py", "g", 1, 5), index)
    for result in (in_report, no_file):
        assert result == CoverageResult(cov=None, cov_unknown=True, executable_lines=0, covered_lines=0)


def test_coverage_duplicate_lines_are_summed() -> None:
    index = index_coverage([LineCoverage("a.py", 1, 1), LineCoverage("a.py", 1, 2)])
    assert index == {"a.py": {1: 3}}


# --- TR-013、TR-014: リスク -------------------------------------------------


def test_risk_formula_by_hand() -> None:
    terms = compute_terms(d=1, cov=0.25, fan_in=2)
    assert terms.distance == pytest.approx(0.5)
    assert terms.uncovered == pytest.approx(0.75)
    assert terms.fanin == pytest.approx(2.0)
    assert terms.risk == pytest.approx(0.75)


def test_unknown_coverage_is_scored_as_zero_coverage() -> None:
    terms = compute_terms(d=0, cov=None, fan_in=0)
    assert terms.uncovered == 1.0
    assert terms.risk == pytest.approx(1.0)


def _candidate(file: str, name: str, d: int = 0, cov: float | None = 0.0, fan_in: int = 0) -> Candidate:
    symbol = _sym(file, name, 1, 2)
    coverage = CoverageResult(cov, cov is None, 0 if cov is None else 2, 0)
    return Candidate(symbol, d, (symbol.id,), Confidence.DIRECT, coverage, fan_in)


def test_ranking_orders_by_risk_then_d_file_name() -> None:
    candidates = [
        _candidate("b.py", "z"),
        _candidate("b.py", "a"),
        _candidate("a.py", "z"),
        _candidate("c.py", "high", fan_in=6),  # リスクが大きい
        _candidate("d.py", "far", d=3),  # リスクが小さい
    ]
    ranked = rank_candidates(candidates, top_n=10, exclude_unknown=False)
    assert [entry.symbol_id for entry in ranked] == ["c.py::high", "a.py::z", "b.py::a", "b.py::z", "d.py::far"]
    assert [entry.rank for entry in ranked] == [1, 2, 3, 4, 5]


def test_ranking_is_independent_of_input_order() -> None:
    candidates = [_candidate("a.py", "x"), _candidate("a.py", "y"), _candidate("b.py", "x", d=1)]
    forward = rank_candidates(candidates, 10, False)
    backward = rank_candidates(list(reversed(candidates)), 10, False)
    assert forward == backward


def test_ranking_rounds_risk_before_comparing() -> None:
    low = _candidate("a.py", "second", cov=0.3)
    high = _candidate("a.py", "first", cov=0.3 + 1e-12)  # 誤差だけ違う
    ranked = rank_candidates([high, low], 10, False)
    assert [entry.name for entry in ranked] == ["first", "second"]  # 丸めると同点で name の昇順


def test_top_n_and_exclude_unknown() -> None:
    candidates = [_candidate("a.py", "a", cov=None), _candidate("b.py", "b", cov=0.5), _candidate("c.py", "c", cov=0.9)]
    assert [e.name for e in rank_candidates(candidates, 2, False)] == ["a", "b"]
    assert [e.name for e in rank_candidates(candidates, 10, True)] == ["b", "c"]
    assert [e.rank for e in rank_candidates(candidates, 10, True)] == [1, 2]


# --- 統合 -------------------------------------------------------------------


def test_analyze_pipeline_end_to_end() -> None:
    symbols = [_sym("c.py", "c", 1, 2), _sym("b.py", "b", 3, 4), _sym("a.py", "a", 3, 4)]
    edges = [_edge("a.py::a", "b.py::b"), _edge("b.py::b", "c.py::c")]
    coverage = [LineCoverage("c.py", 1, 1), LineCoverage("c.py", 2, 1), LineCoverage("b.py", 3, 1), LineCoverage("b.py", 4, 0)]
    result = analyze(
        [ChangeRange("c.py", 2, 2)],
        symbols,
        edges,
        coverage,
        top_n=10,
        max_depth=5,
        edges_mode=EdgesMode.ALL,
        exclude_unknown=False,
        skipped_files=["z.py", "y.py"],
    )
    assert [e.symbol_id for e in result.entries] == ["b.py::b", "a.py::a", "c.py::c"]
    by_name = {e.name: e for e in result.entries}
    assert by_name["b"].risk == pytest.approx(0.5 * 0.5 * 1.584962500721156)
    assert by_name["a"].cov_unknown is True
    assert by_name["a"].path == ("a.py::a", "b.py::b", "c.py::c")
    assert result.summary.seeds == ("c.py::c",)
    assert result.summary.reached_count == 3
    assert result.summary.unknown_count == 1
    assert result.summary.skipped_files == ("y.py", "z.py")
    assert result.summary.truncated is False


def test_analyze_with_no_seed_returns_empty_result() -> None:
    result = analyze(
        [ChangeRange("x.py", 1, 1)],
        [_sym("a.py", "f", 1, 2)],
        [],
        [],
        top_n=10,
        max_depth=5,
        edges_mode=EdgesMode.ALL,
        exclude_unknown=False,
    )
    assert result.entries == ()
    assert result.summary.seeds == ()

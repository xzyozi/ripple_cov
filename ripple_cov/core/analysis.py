"""コアの入口。IR を受け取り、RunResult を返す（アダプタには依存しない）。"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from ripple_cov.core.coverage import compute_coverage, index_coverage
from ripple_cov.core.risk import Candidate, build_entries, score_candidates
from ripple_cov.core.seed import find_seeds
from ripple_cov.core.subgraph import extract_subgraph
from ripple_cov.core.trace import fan_in_counts, trace_callers
from ripple_cov.ir import (
    ChangeRange,
    DependencyEdge,
    EdgesMode,
    LineCoverage,
    RunResult,
    RunSummary,
    SymbolNode,
)


def analyze(
    changes: Iterable[ChangeRange],
    symbols: Sequence[SymbolNode],
    edges: Sequence[DependencyEdge],
    coverage: Iterable[LineCoverage],
    *,
    top_n: int,
    max_depth: int,
    edges_mode: EdgesMode,
    exclude_unknown: bool,
    skipped_files: Sequence[str] = (),
) -> RunResult:
    """Seed 特定 → 逆辺探索 → カバー率の結合 → リスク算出・順位付け。"""
    symbol_map = {symbol.id: symbol for symbol in symbols}
    seeds = find_seeds(changes, symbols)
    trace = trace_callers(seeds, edges, edges_mode, max_depth)
    fan_in = fan_in_counts(edges, edges_mode)
    cov_index = index_coverage(coverage)

    candidates: list[Candidate] = []
    for symbol_id, reached in trace.reached.items():
        symbol = symbol_map.get(symbol_id)
        if symbol is None:
            continue
        candidates.append(
            Candidate(
                symbol=symbol,
                d=reached.d,
                path=reached.path,
                path_confidence=reached.path_confidence,
                coverage=compute_coverage(symbol, cov_index),
                fan_in=fan_in.get(symbol_id, 0),
            )
        )

    unknown_count = sum(1 for candidate in candidates if candidate.coverage.cov_unknown)
    scored = score_candidates(candidates)
    entries = build_entries(scored, top_n, exclude_unknown)
    subgraph = extract_subgraph(scored, entries, edges, edges_mode)
    summary = RunSummary(
        seeds=tuple(seeds),
        reached_count=len(candidates),
        truncated=trace.truncated,
        unknown_count=unknown_count,
        excluded_unknown=exclude_unknown,
        skipped_files=tuple(sorted(skipped_files)),
        edges=edges_mode,
        max_depth=max_depth,
        top_n=top_n,
    )
    return RunResult(tuple(entries), summary, subgraph)

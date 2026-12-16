"""C-010 サブグラフ抽出（RIP-DD-001 の F-011）。

順位表の各関数の影響パス上にある関数と辺を取り出す。探索の規則（C-005）は変えない。
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from ripple_cov.core.risk import Scored
from ripple_cov.core.trace import edge_confidences
from ripple_cov.ir import DependencyEdge, EdgesMode, RiskEntry, SubGraph, SubGraphEdge, SubGraphNode


def extract_subgraph(
    scored: Sequence[Scored],
    entries: Sequence[RiskEntry],
    edges: Iterable[DependencyEdge],
    mode: EdgesMode,
) -> SubGraph:
    """順位表（entries）の path に現れる関数を、ノードにする。

    - `scored` は、到達した全関数を順位付けの順に並べたもの（exclude_unknown と top_n の絞り込みの前）。
    - 辺は、各 path の隣り合う2要素（呼ぶ側 → 呼ばれる側）だけから作る。
    - ノードの並びは d の昇順、同じ d の中は順位付けの順。辺の並びは (src_id, dst_id) の昇順。
    """
    if not entries:
        return SubGraph()

    order = {candidate.symbol.id: position for position, (candidate, _terms) in enumerate(scored)}
    by_id = {candidate.symbol.id: (candidate, terms) for candidate, terms in scored}
    rank_of = {entry.symbol_id: entry.rank for entry in entries}

    node_ids: set[str] = set()
    pairs: set[tuple[str, str]] = set()
    for entry in entries:
        node_ids.update(entry.path)
        pairs.update(zip(entry.path, entry.path[1:], strict=False))

    present = [symbol_id for symbol_id in node_ids if symbol_id in by_id]
    present.sort(key=lambda symbol_id: (by_id[symbol_id][0].d, order[symbol_id]))
    nodes: list[SubGraphNode] = []
    for symbol_id in present:
        candidate, terms = by_id[symbol_id]
        symbol = candidate.symbol
        nodes.append(
            SubGraphNode(
                symbol_id=symbol.id,
                file=symbol.file,
                name=symbol.name,
                kind=symbol.kind,
                start_line=symbol.start_line,
                end_line=symbol.end_line,
                d=candidate.d,
                is_seed=candidate.d == 0,
                rank=rank_of.get(symbol_id),
                risk=terms.risk,
                cov=candidate.coverage.cov,
                cov_unknown=candidate.coverage.cov_unknown,
                fan_in=candidate.fan_in,
                path=candidate.path,
                path_confidence=candidate.path_confidence,
            )
        )

    present_set = set(present)
    confidences = edge_confidences(edges, mode)
    sub_edges = [
        SubGraphEdge(src, dst, confidences[(src, dst)])
        for src, dst in sorted(pairs)
        if src in present_set and dst in present_set and (src, dst) in confidences
    ]
    return SubGraph(tuple(nodes), tuple(sub_edges))

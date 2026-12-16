"""C-010 サブグラフ抽出のテスト（TR-021、TR-022）。"""

from __future__ import annotations

from ripple_cov.core.analysis import analyze
from ripple_cov.ir import (
    ChangeRange,
    Confidence,
    DependencyEdge,
    EdgesMode,
    EdgeType,
    LineCoverage,
    RunResult,
    SymbolKind,
    SymbolNode,
)


def _sym(file: str, name: str, start: int = 1, end: int = 2) -> SymbolNode:
    return SymbolNode(f"{file}::{name}", file, name, SymbolKind.FUNCTION, start, end)


def _edge(src: str, dst: str, confidence: Confidence = Confidence.DIRECT) -> DependencyEdge:
    return DependencyEdge(src, dst, EdgeType.CALL, confidence)


C, B, A, X = "c.py::c", "b.py::b", "a.py::a", "x.py::x"
SYMBOLS = [_sym("c.py", "c"), _sym("b.py", "b"), _sym("a.py", "a"), _sym("x.py", "x")]
# x → a → b → c（c が Seed）。x → a は heuristic
EDGES = [_edge(A, B), _edge(B, C), _edge(X, A, Confidence.HEURISTIC)]
COVERAGE = [
    LineCoverage("c.py", 1, 1),
    LineCoverage("c.py", 2, 1),
    LineCoverage("b.py", 1, 1),
    LineCoverage("b.py", 2, 0),
    LineCoverage("a.py", 1, 0),
    LineCoverage("a.py", 2, 0),
    LineCoverage("x.py", 1, 0),
    LineCoverage("x.py", 2, 0),
]


def _run(
    *,
    top_n: int = 10,
    exclude_unknown: bool = False,
    mode: EdgesMode = EdgesMode.ALL,
    edges: list[DependencyEdge] | None = None,
    coverage: list[LineCoverage] | None = None,
    changes: list[ChangeRange] | None = None,
) -> RunResult:
    return analyze(
        changes if changes is not None else [ChangeRange("c.py", 1, 1)],
        SYMBOLS,
        EDGES if edges is None else edges,
        COVERAGE if coverage is None else coverage,
        top_n=top_n,
        max_depth=5,
        edges_mode=mode,
        exclude_unknown=exclude_unknown,
    )


def test_nodes_are_union_of_paths_and_edges_come_from_path_pairs() -> None:
    result = _run()
    sub = result.subgraph
    assert {node.symbol_id for node in sub.nodes} == {C, B, A, X}
    assert [(e.src_id, e.dst_id, e.confidence) for e in sub.edges] == [
        (A, B, Confidence.DIRECT),
        (B, C, Confidence.DIRECT),
        (X, A, Confidence.HEURISTIC),
    ]
    # 順位表のすべての関数に rank が付く
    assert {node.symbol_id: node.rank for node in sub.nodes} == {entry.symbol_id: entry.rank for entry in result.entries}


def test_nodes_outside_top_n_have_no_rank_but_keep_values() -> None:
    result = _run(top_n=1)
    top = result.entries[0]
    sub = result.subgraph
    assert {node.symbol_id for node in sub.nodes} == set(top.path)
    by_id = {node.symbol_id: node for node in sub.nodes}
    assert by_id[top.symbol_id].rank == 1
    others = [node for node in sub.nodes if node.symbol_id != top.symbol_id]
    assert others
    assert all(node.rank is None for node in others)
    # 順位表に載っていない関数も、リスクなどの値を持つ
    full = {entry.symbol_id: entry for entry in _run().entries}
    for node in others:
        assert node.risk == full[node.symbol_id].risk
        assert node.cov == full[node.symbol_id].cov
        assert node.path == full[node.symbol_id].path


def test_edges_only_include_path_pairs() -> None:
    # c → b は呼び出しだが、b の path に c → b の向きは出ない。a → c の近道は、a の最短経路に含まれない。
    edges = [*EDGES, _edge(A, C)]
    result = _run(edges=edges, top_n=1)
    pairs = {(e.src_id, e.dst_id) for e in result.subgraph.edges}
    top = result.entries[0]
    assert pairs == set(zip(top.path, top.path[1:], strict=False))


def test_every_edge_goes_from_layer_d_plus_one_to_layer_d() -> None:
    result = _run()
    by_id = {node.symbol_id: node for node in result.subgraph.nodes}
    assert result.subgraph.edges
    for edge in result.subgraph.edges:
        assert by_id[edge.src_id].d == by_id[edge.dst_id].d + 1


def test_nodes_are_ordered_by_d_then_ranking_order() -> None:
    result = _run()
    nodes = result.subgraph.nodes
    assert [node.d for node in nodes] == sorted(node.d for node in nodes)
    assert [node.symbol_id for node in nodes] == [C, B, A, X]
    seeds = [node.symbol_id for node in nodes if node.is_seed]
    assert seeds == [C]


def test_edge_confidence_prefers_direct_when_both_exist() -> None:
    edges = [*EDGES, _edge(X, A, Confidence.DIRECT)]
    result = _run(edges=edges)
    by_pair = {(e.src_id, e.dst_id): e.confidence for e in result.subgraph.edges}
    assert by_pair[(X, A)] is Confidence.DIRECT


def test_direct_mode_drops_heuristic_nodes() -> None:
    result = _run(mode=EdgesMode.DIRECT)
    assert X not in {node.symbol_id for node in result.subgraph.nodes}
    assert all(edge.confidence is Confidence.DIRECT for edge in result.subgraph.edges)


def test_empty_when_no_seed() -> None:
    result = _run(changes=[ChangeRange("zzz.py", 1, 1)])
    assert result.entries == ()
    assert result.subgraph.nodes == ()
    assert result.subgraph.edges == ()


def test_empty_when_everything_is_excluded() -> None:
    result = _run(exclude_unknown=True, coverage=[])
    assert result.entries == ()
    assert result.subgraph.nodes == ()
    assert result.subgraph.edges == ()


def test_excluded_unknown_nodes_can_still_appear_on_paths() -> None:
    """a は Cov 不明で順位表から外れるが、x（既知）の path には現れないので、ノードにもならない。"""
    coverage = [line for line in COVERAGE if line.file != "a.py"]
    result = _run(exclude_unknown=True, coverage=coverage)
    ranked = {entry.symbol_id for entry in result.entries}
    assert A not in ranked
    nodes = {node.symbol_id for node in result.subgraph.nodes}
    for entry in result.entries:
        assert set(entry.path) <= nodes
    # x の path は a を通るので、a は rank なしのノードとして残る
    assert X in ranked
    assert A in nodes
    assert next(n for n in result.subgraph.nodes if n.symbol_id == A).rank is None

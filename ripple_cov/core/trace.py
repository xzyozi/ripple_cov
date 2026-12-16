"""C-005 逆辺探索・影響パス（RIP-DD-001 の F-005）。"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass

from ripple_cov.ir import Confidence, DependencyEdge, EdgesMode


@dataclass(frozen=True)
class Reached:
    """探索で到達した関数。"""

    d: int
    path: tuple[str, ...]  # 呼び出し元から Seed まで。各要素が次の要素を呼ぶ
    path_confidence: Confidence


@dataclass(frozen=True)
class TraceResult:
    reached: dict[str, Reached]
    truncated: bool


def _select(edges: Iterable[DependencyEdge], mode: EdgesMode) -> list[DependencyEdge]:
    if mode is EdgesMode.DIRECT:
        return [edge for edge in edges if edge.confidence is Confidence.DIRECT]
    return list(edges)


def edge_confidences(edges: Iterable[DependencyEdge], mode: EdgesMode) -> dict[tuple[str, str], Confidence]:
    """（呼ぶ側, 呼ばれる側）ごとの信頼度。探索に使う辺のうち direct があれば direct、なければ heuristic。"""
    result: dict[tuple[str, str], Confidence] = {}
    for edge in _select(edges, mode):
        key = (edge.src_id, edge.dst_id)
        if result.get(key) is not Confidence.DIRECT:
            result[key] = edge.confidence
    return result


def fan_in_counts(edges: Iterable[DependencyEdge], mode: EdgesMode) -> dict[str, int]:
    """各関数の直接の呼び出し元の数。重複は1つと数え、自己再帰は除く。"""
    callers: dict[str, set[str]] = {}
    for edge in _select(edges, mode):
        if edge.src_id != edge.dst_id:
            callers.setdefault(edge.dst_id, set()).add(edge.src_id)
    return {dst: len(srcs) for dst, srcs in callers.items()}


def trace_callers(
    seeds: Iterable[str],
    edges: Iterable[DependencyEdge],
    mode: EdgesMode,
    max_depth: int,
) -> TraceResult:
    """Seed から呼び出し元の方向へ幅優先探索し、最短ホップ数 d と最短経路を求める。

    - 訪問済みの関数は再訪しない（再帰・相互呼び出しでも止まる）。
    - Seed と各関数の呼び出し元は id の昇順で処理する（同じ距離なら最初に見つけた経路を採用）。
    - d が max_depth の関数から先へは進まない。未訪問の呼び出し元が残っていれば truncated。
    """
    callers: dict[str, dict[str, Confidence]] = {}
    for edge in _select(edges, mode):
        by_src = callers.setdefault(edge.dst_id, {})
        # 同じ組に direct があれば direct を優先する
        if by_src.get(edge.src_id) is not Confidence.DIRECT:
            by_src[edge.src_id] = edge.confidence

    reached: dict[str, Reached] = {}
    queue: deque[str] = deque()
    for seed in sorted(set(seeds)):
        reached[seed] = Reached(0, (seed,), Confidence.DIRECT)
        queue.append(seed)

    truncated = False
    while queue:
        current = queue.popleft()
        state = reached[current]
        for src in sorted(callers.get(current, {})):
            if src in reached:
                continue
            if state.d >= max_depth:
                truncated = True
                continue
            hop = callers[current][src]
            confidence = (
                Confidence.HEURISTIC
                if hop is Confidence.HEURISTIC or state.path_confidence is Confidence.HEURISTIC
                else Confidence.DIRECT
            )
            reached[src] = Reached(state.d + 1, (src, *state.path), confidence)
            queue.append(src)
    return TraceResult(reached, truncated)

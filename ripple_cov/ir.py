"""中間表現（IR）と結果の型（RIP-DD-001 の 2.3 / 2.4）。

コアとアダプタの契約であり、言語・カバレッジ形式に依存しない。
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path


class SymbolKind(str, Enum):
    FUNCTION = "function"
    METHOD = "method"
    STRUCT = "struct"


class EdgeType(str, Enum):
    CALL = "call"
    TYPE_REF = "type_ref"
    OVERRIDE = "override"


class Confidence(str, Enum):
    DIRECT = "direct"
    HEURISTIC = "heuristic"


class EdgesMode(str, Enum):
    """探索に使う辺の選択。`direct` は direct の辺だけ、`all` は heuristic を含める。"""

    DIRECT = "direct"
    ALL = "all"


@dataclass(frozen=True)
class ChangeRange:
    """変更後のファイルでの変更行範囲（両端を含む）。"""

    file: str
    start_line: int
    end_line: int


@dataclass(frozen=True)
class SymbolNode:
    id: str
    file: str
    name: str
    kind: SymbolKind
    start_line: int
    end_line: int


@dataclass(frozen=True)
class DependencyEdge:
    """src が dst を呼ぶ（向きは「呼ぶ側 → 呼ばれる側」）。"""

    src_id: str
    dst_id: str
    edge_type: EdgeType
    confidence: Confidence


@dataclass(frozen=True)
class LineCoverage:
    """1行のカバレッジ。`hits` が None の行は未計測。"""

    file: str
    line: int
    hits: int | None


@dataclass(frozen=True)
class RiskEntry:
    """順位表の1行。"""

    rank: int
    symbol_id: str
    file: str
    name: str
    kind: SymbolKind
    start_line: int
    end_line: int
    d: int
    cov: float | None
    cov_unknown: bool
    executable_lines: int
    covered_lines: int
    fan_in: int
    term_distance: float
    term_uncovered: float
    term_fanin: float
    risk: float
    path: tuple[str, ...]
    path_confidence: Confidence


@dataclass(frozen=True)
class RunSummary:
    seeds: tuple[str, ...]
    reached_count: int
    truncated: bool
    unknown_count: int
    excluded_unknown: bool
    skipped_files: tuple[str, ...]
    edges: EdgesMode
    max_depth: int
    top_n: int


@dataclass(frozen=True)
class SubGraphNode:
    """サブグラフのノード（RIP-DD-001 の 2.4）。順位表に載っていない関数は rank が None。"""

    symbol_id: str
    file: str
    name: str
    kind: SymbolKind
    start_line: int
    end_line: int
    d: int
    is_seed: bool
    rank: int | None
    risk: float
    cov: float | None
    cov_unknown: bool
    fan_in: int
    path: tuple[str, ...]
    path_confidence: Confidence


@dataclass(frozen=True)
class SubGraphEdge:
    """src が dst を呼ぶ辺。confidence は探索に使った辺のうち direct があれば direct。"""

    src_id: str
    dst_id: str
    confidence: Confidence


@dataclass(frozen=True)
class SubGraph:
    """順位表の各関数の影響パス上にある関数と辺（HTML に描く範囲）。"""

    nodes: tuple[SubGraphNode, ...] = ()
    edges: tuple[SubGraphEdge, ...] = ()


@dataclass(frozen=True)
class RunResult:
    entries: tuple[RiskEntry, ...]
    summary: RunSummary
    subgraph: SubGraph = SubGraph()


@dataclass(frozen=True)
class RunOptions:
    """実行の設定（RIP-DD-001 の 2.3.2）。"""

    repo_root: Path
    base: str | None
    diff_file: Path | None
    coverage_path: Path
    top_n: int = 10
    max_depth: int = 5
    edges: EdgesMode = EdgesMode.ALL
    exclude_unknown: bool = False
    html_path: Path | None = None

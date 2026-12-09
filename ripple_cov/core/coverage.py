"""C-006 カバー率の結合（RIP-DD-001 の F-006）。"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from ripple_cov.ir import LineCoverage, SymbolNode


@dataclass(frozen=True)
class CoverageResult:
    cov: float | None  # 不明なら None
    cov_unknown: bool
    executable_lines: int
    covered_lines: int


CoverageIndex = dict[str, dict[int, int]]


def index_coverage(lines: Iterable[LineCoverage]) -> CoverageIndex:
    """file → {line → hits} の索引にする。未計測（hits が None）の行は含めない。同じ行は合計する。"""
    index: CoverageIndex = {}
    for entry in lines:
        if entry.hits is None:
            continue
        per_file = index.setdefault(entry.file, {})
        per_file[entry.line] = per_file.get(entry.line, 0) + entry.hits
    return index


def compute_coverage(symbol: SymbolNode, index: CoverageIndex) -> CoverageResult:
    """関数の行範囲のうち、実行可能な行（hits がある行）に対するカバー率を求める。

    ファイルがレポートに無い、または実行可能行が0なら「不明」（cov は None）。
    """
    per_file = index.get(symbol.file)
    if per_file is None:
        return CoverageResult(None, True, 0, 0)
    executable = [hits for line, hits in per_file.items() if symbol.start_line <= line <= symbol.end_line]
    if not executable:
        return CoverageResult(None, True, 0, 0)
    covered = sum(1 for hits in executable if hits > 0)
    return CoverageResult(covered / len(executable), False, len(executable), covered)

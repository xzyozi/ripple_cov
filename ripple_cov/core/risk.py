"""C-007 リスク算出・順位付け（RIP-DD-001 の F-007）。"""

from __future__ import annotations

from dataclasses import dataclass
import math

from ripple_cov.core.coverage import CoverageResult
from ripple_cov.ir import Confidence, RiskEntry, SymbolNode

_ROUND_DIGITS = 9


@dataclass(frozen=True)
class Terms:
    distance: float
    uncovered: float
    fanin: float
    risk: float


def compute_terms(d: int, cov: float | None, fan_in: int) -> Terms:
    """`Risk = 1/(d+1) × (1 − Cov) × log2(FanIn + 2)`。Cov が不明（None）なら Cov = 0 として扱う。"""
    distance = 1.0 / (d + 1)
    uncovered = 1.0 - (cov if cov is not None else 0.0)
    fanin = math.log2(fan_in + 2)
    return Terms(distance, uncovered, fanin, distance * uncovered * fanin)


@dataclass(frozen=True)
class Candidate:
    """順位付けの前の1関数。"""

    symbol: SymbolNode
    d: int
    path: tuple[str, ...]
    path_confidence: Confidence
    coverage: CoverageResult
    fan_in: int


Scored = tuple[Candidate, Terms]


def score_candidates(candidates: list[Candidate]) -> list[Scored]:
    """全候補にリスクを付け、順位付けの順序（リスクの降順）に並べる。絞り込みはしない。

    同点は d の昇順、file の昇順、name の昇順、id の昇順。リスクは小数第9位に丸めてから比べる。
    """
    scored = [
        (candidate, compute_terms(candidate.d, candidate.coverage.cov, candidate.fan_in)) for candidate in candidates
    ]
    scored.sort(
        key=lambda item: (
            -round(item[1].risk, _ROUND_DIGITS),
            item[0].d,
            item[0].symbol.file,
            item[0].symbol.name,
            item[0].symbol.id,
        )
    )
    return scored


def build_entries(scored: list[Scored], top_n: int, exclude_unknown: bool) -> list[RiskEntry]:
    """採点済みの候補（順位付けの順）から、上位 top_n 件に順位を付ける。"""
    if exclude_unknown:
        scored = [(candidate, terms) for candidate, terms in scored if not candidate.coverage.cov_unknown]
    entries: list[RiskEntry] = []
    for rank, (candidate, terms) in enumerate(scored[:top_n], start=1):
        symbol = candidate.symbol
        entries.append(
            RiskEntry(
                rank=rank,
                symbol_id=symbol.id,
                file=symbol.file,
                name=symbol.name,
                kind=symbol.kind,
                start_line=symbol.start_line,
                end_line=symbol.end_line,
                d=candidate.d,
                cov=candidate.coverage.cov,
                cov_unknown=candidate.coverage.cov_unknown,
                executable_lines=candidate.coverage.executable_lines,
                covered_lines=candidate.coverage.covered_lines,
                fan_in=candidate.fan_in,
                term_distance=terms.distance,
                term_uncovered=terms.uncovered,
                term_fanin=terms.fanin,
                risk=terms.risk,
                path=candidate.path,
                path_confidence=candidate.path_confidence,
            )
        )
    return entries


def rank_candidates(candidates: list[Candidate], top_n: int, exclude_unknown: bool) -> list[RiskEntry]:
    """リスクの降順に並べ、上位 top_n 件に順位を付ける。"""
    return build_entries(score_candidates(candidates), top_n, exclude_unknown)

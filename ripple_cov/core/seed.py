"""C-004 Seed特定（RIP-DD-001 の F-004）。"""

from __future__ import annotations

from collections.abc import Iterable

from ripple_cov.ir import ChangeRange, SymbolNode


def find_seeds(changes: Iterable[ChangeRange], symbols: Iterable[SymbolNode]) -> list[str]:
    """変更行範囲と行範囲が1行でも重なる SymbolNode の id を、昇順で返す。

    行範囲は両端を含む。入れ子の関数の内側の変更は、内側と外側の両方が Seed になる。
    関数の外（モジュール直下、クラス本体）だけの変更は Seed にならない。
    """
    by_file: dict[str, list[SymbolNode]] = {}
    for symbol in symbols:
        by_file.setdefault(symbol.file, []).append(symbol)
    seeds: set[str] = set()
    for change in changes:
        for symbol in by_file.get(change.file, []):
            if symbol.start_line <= change.end_line and change.start_line <= symbol.end_line:
                seeds.add(symbol.id)
    return sorted(seeds)

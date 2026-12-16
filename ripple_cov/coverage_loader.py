"""C-008 カバレッジ形式の判定と読み込み（RIP-DD-001 の F-010）。

形式は拡張子ではなく中身で判定する。別の引数（--coverage-format）は設けない。
"""

from __future__ import annotations

from enum import Enum
from pathlib import Path

from ripple_cov.adapters.cobertura import load_coverage as load_cobertura
from ripple_cov.adapters.lcov import load_lcov
from ripple_cov.errors import CoverageError
from ripple_cov.ir import LineCoverage


class CoverageFormat(str, Enum):
    COBERTURA = "cobertura"
    LCOV = "lcov"


def detect_format(text: str) -> CoverageFormat:
    """先頭が `<` なら Cobertura、行頭が `SF:` の行があれば LCOV。どちらでもなければ E-004。"""
    stripped = text.lstrip()
    if stripped.startswith("<"):
        return CoverageFormat.COBERTURA
    for raw in text.split("\n"):
        if raw.rstrip("\r").startswith("SF:"):
            return CoverageFormat.LCOV
    raise CoverageError("カバレッジの形式を判定できません（Cobertura XML でも LCOV でもありません）")


def load_coverage_file(path: Path, repo_root: Path) -> list[LineCoverage]:
    """カバレッジファイルの形式を中身で判定し、LineCoverage の一覧を返す。"""
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise CoverageError(f"カバレッジファイルを読めません: {path}（{exc.__class__.__name__}）") from exc
    # 判定だけが目的なので、UTF-8 以外の XML でも判定できるように、復号の誤りは置き換える
    text = data.decode("utf-8-sig", errors="replace")
    if detect_format(text) is CoverageFormat.COBERTURA:
        return load_cobertura(path, repo_root)
    return load_lcov(path, repo_root)

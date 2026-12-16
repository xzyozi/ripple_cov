"""入力アダプタで共通のパス処理。"""

from __future__ import annotations

from pathlib import Path


def to_repo_relative(candidate: Path, repo_root: Path) -> str | None:
    """候補のパスが repo_root の中にあれば、`/` 区切りの相対パスを返す。外ならば None。"""
    try:
        resolved = candidate.resolve()
        return resolved.relative_to(repo_root).as_posix()
    except (ValueError, OSError):
        return None

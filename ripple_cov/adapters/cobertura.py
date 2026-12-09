"""C-003 Coberturaアダプタ（RIP-DD-001 の F-003）。

Cobertura XML の行ごとの実行回数を LineCoverage にする。
XML は標準ライブラリの ElementTree で読む。悪意のある XML への耐性は限定的なので、
利用者自身のテスト実行が作ったファイルだけを指定する（RIP-IF-001 の 4.1.5）。
"""

from __future__ import annotations

from pathlib import Path
import xml.etree.ElementTree as ET

from ripple_cov.errors import CoverageError
from ripple_cov.ir import LineCoverage


def _to_repo_relative(candidate: Path, repo_root: Path) -> str | None:
    """候補のパスが repo_root の中にあれば、`/` 区切りの相対パスを返す。"""
    try:
        resolved = candidate.resolve()
        return resolved.relative_to(repo_root).as_posix()
    except (ValueError, OSError):
        return None


def _resolve_file(filename: str, sources: list[str], repo_root: Path) -> str | None:
    """Cobertura の filename を、リポジトリルート相対のパスにする。

    `source` を基準にした候補を先に試し、次に filename 自体をルート相対として試す。
    ディスク上に存在する最初の候補を採用する。ルートの外にあるものは None。
    """
    candidates: list[Path] = []
    for source in sources:
        candidates.append(Path(source) / filename)
    candidates.append(repo_root / filename)
    for candidate in candidates:
        relative = _to_repo_relative(candidate, repo_root)
        if relative is not None and (repo_root / relative).is_file():
            return relative
    return None


def load_coverage(path: Path, repo_root: Path) -> list[LineCoverage]:
    """Cobertura XML を読み、LineCoverage の一覧（file, line の昇順）を返す。"""
    root_dir = repo_root.resolve()
    try:
        tree = ET.parse(path)
    except OSError as exc:
        raise CoverageError(f"カバレッジファイルを読めません: {path}（{exc.__class__.__name__}）") from exc
    except ET.ParseError as exc:
        raise CoverageError(f"カバレッジファイルが XML として不正です: {path}（{exc}）") from exc
    root = tree.getroot()
    if root.tag != "coverage":
        raise CoverageError(f"Cobertura 形式ではありません（ルート要素が coverage ではない）: {path}")

    sources = [(element.text or "").strip() for element in root.iter("source")]
    sources = [source for source in sources if source]

    hits_by_line: dict[tuple[str, int], int] = {}
    for cls in root.iter("class"):
        filename = cls.get("filename")
        lines = cls.find("lines")
        if not filename or lines is None:
            continue
        relative = _resolve_file(filename, sources, root_dir)
        if relative is None:
            continue
        for line in lines.findall("line"):
            try:
                number = int(line.get("number", ""))
                hits = int(line.get("hits", ""))
            except ValueError as exc:
                raise CoverageError(f"line 要素の number / hits が整数ではありません: {filename}") from exc
            if number < 1 or hits < 0:
                raise CoverageError(f"line 要素の値が範囲外です: {filename} number={number} hits={hits}")
            key = (relative, number)
            hits_by_line[key] = hits_by_line.get(key, 0) + hits
    return [LineCoverage(file, line, hits) for (file, line), hits in sorted(hits_by_line.items())]

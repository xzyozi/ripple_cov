"""C-009 LCOVアダプタ（RIP-DD-001 の F-009）。

LCOV の `SF:` / `DA:` / `end_of_record` から、行ごとの実行回数を LineCoverage にする。
分岐・関数のカバレッジなど、使わない記録は無視する。実ツール（lcov、gcov など）の出力での
確認は未実施で、パスの表記や実行回数の書式が異なる場合は E-004 か Cov「不明」になる。
"""

from __future__ import annotations

from pathlib import Path

from ripple_cov.adapters._paths import to_repo_relative
from ripple_cov.errors import CoverageError
from ripple_cov.ir import LineCoverage

_SF = "SF:"
_DA = "DA:"
_END = "end_of_record"


def _non_negative_int(text: str) -> int | None:
    """ASCII の数字だけからなる文字列を整数にする。符号・指数・小数・空白は不可。"""
    if text.isascii() and text.isdigit():
        return int(text)
    return None


def _resolve_file(source: str, repo_root: Path) -> str | None:
    """`SF:` のパスを、リポジトリルート相対のパスにする。ルートの外、または存在しなければ None。"""
    normalized = source.replace("\\", "/")
    if not normalized:
        return None
    candidate = Path(normalized)
    if not candidate.is_absolute():
        candidate = repo_root / candidate
    relative = to_repo_relative(candidate, repo_root)
    if relative is not None and (repo_root / relative).is_file():
        return relative
    return None


def parse_lcov(text: str, repo_root: Path) -> list[LineCoverage]:
    """LCOV のテキストを LineCoverage の一覧（file, line の昇順）にする。"""
    root_dir = repo_root.resolve()
    hits_by_line: dict[tuple[str, int], int] = {}
    in_record = False
    current: str | None = None  # None は、ルート外・存在しないファイル（DA を捨てる）
    for number, raw in enumerate(text.split("\n"), start=1):
        line = raw.rstrip("\r")
        if not line:
            continue
        if line.startswith(_SF):
            in_record = True
            current = _resolve_file(line[len(_SF) :].strip(), root_dir)
        elif line == _END:
            in_record = False
            current = None
        elif line.startswith(_DA):
            if not in_record:
                raise CoverageError(f"LCOV の DA が SF より前にあります（{number} 行目）")
            fields = line[len(_DA) :].split(",")
            if len(fields) < 2:
                raise CoverageError(f"LCOV の DA の項目が足りません（{number} 行目）")
            lineno = _non_negative_int(fields[0])
            hits = _non_negative_int(fields[1])
            if lineno is None or hits is None:
                raise CoverageError(f"LCOV の DA の行番号・実行回数が整数ではありません（{number} 行目）")
            if lineno < 1:
                raise CoverageError(f"LCOV の DA の行番号が範囲外です（{number} 行目）")
            if current is not None:
                key = (current, lineno)
                hits_by_line[key] = hits_by_line.get(key, 0) + hits
        # TN、FN、FNDA、FNF、FNH、BRDA、BRF、BRH、LF、LH、未知の記録は無視する
    return [LineCoverage(file, line, hits) for (file, line), hits in sorted(hits_by_line.items())]


def load_lcov(path: Path, repo_root: Path) -> list[LineCoverage]:
    """LCOV ファイルを読み、LineCoverage の一覧を返す。"""
    try:
        text = path.read_bytes().decode("utf-8-sig")
    except OSError as exc:
        raise CoverageError(f"カバレッジファイルを読めません: {path}（{exc.__class__.__name__}）") from exc
    except UnicodeDecodeError as exc:
        raise CoverageError(f"LCOV を UTF-8 として読めません: {path}") from exc
    return parse_lcov(text, repo_root)

"""C-001 Git差分アダプタ（RIP-DD-001 の F-001）。

`git diff --unified=0` の結果を、ファイルごとの変更行範囲（ChangeRange）にする。
"""

from __future__ import annotations

from pathlib import Path
import re
import subprocess

from ripple_cov.errors import GitError, InputReadError, UsageError
from ripple_cov.ir import ChangeRange

GIT_TIMEOUT_SECONDS = 60

_HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
_MAX_MESSAGE = 300


def validate_base(base: str) -> None:
    """`--base` の値を検証する。先頭が `-` のものはオプションの混入として拒否する。"""
    if not base or base.startswith("-"):
        raise UsageError(f"--base の値が不正です: {base!r}（先頭が '-' のリビジョンは指定できません）")


def fetch_diff(repo_root: Path, base: str, timeout: int = GIT_TIMEOUT_SECONDS) -> str:
    """`git diff` を実行して、差分の本文を返す。シェルを介さない。"""
    validate_base(base)
    command = [
        "git",
        "-C",
        str(repo_root),
        "-c",
        "core.quotePath=false",
        "diff",
        "--unified=0",
        "--no-color",
        "--no-ext-diff",
        "--no-textconv",
        "--no-renames",
        "--relative",
        base,
        "--",
    ]
    try:
        completed = subprocess.run(command, capture_output=True, timeout=timeout, check=False)
    except FileNotFoundError as exc:
        raise GitError("git が見つかりません") from exc
    except subprocess.TimeoutExpired as exc:
        raise GitError(f"git diff が {timeout} 秒を超えました") from exc
    except OSError as exc:
        raise GitError(f"git を実行できません: {exc.__class__.__name__}") from exc
    if completed.returncode != 0:
        detail = completed.stderr.decode("utf-8", errors="replace").strip().splitlines()
        message = detail[0] if detail else f"終了コード {completed.returncode}"
        raise GitError(f"git diff に失敗しました: {message[:_MAX_MESSAGE]}")
    return completed.stdout.decode("utf-8", errors="replace")


def read_diff_file(path: Path) -> str:
    try:
        return path.read_bytes().decode("utf-8", errors="replace")
    except OSError as exc:
        raise InputReadError(f"差分ファイルを読めません: {path}（{exc.__class__.__name__}）") from exc


def _unquote(path: str) -> str:
    """git が特殊文字を含むパスにつける引用符を外す。"""
    if len(path) >= 2 and path.startswith('"') and path.endswith('"'):
        inner = path[1:-1]
        return inner.replace('\\"', '"').replace("\\\\", "\\")
    return path


def _new_path(header: str) -> str | None:
    """`+++ ` 行のパスを返す。削除されたファイル（/dev/null）は None。"""
    raw = header[4:].split("\t", 1)[0].strip()
    path = _unquote(raw)
    if path == "/dev/null":
        return None
    if path.startswith("b/"):
        path = path[2:]
    return path.replace("\\", "/")


def parse_diff(text: str) -> list[ChangeRange]:
    """差分の本文を ChangeRange の一覧にする。

    - 「変更後」側の開始行と行数を使う。行数の省略は1行。
    - 削除だけの変更（変更後の行数が0）は、直前の行 c から c+1 までの範囲にする。
    """
    ranges: list[ChangeRange] = []
    current: str | None = None
    for line in text.splitlines():
        if line.startswith("+++ "):
            current = _new_path(line)
            continue
        if line.startswith("--- ") or current is None:
            continue
        match = _HUNK_RE.match(line)
        if match is None:
            continue
        start = int(match.group(1))
        count = 1 if match.group(2) is None else int(match.group(2))
        if count == 0:
            ranges.append(ChangeRange(current, max(start, 1), start + 1))
        else:
            ranges.append(ChangeRange(current, start, start + count - 1))
    return ranges

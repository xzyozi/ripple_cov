"""C-008 CLI（RIP-IF-001）。引数の解釈、実行、出力、終了コード。"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path
import subprocess
import sys
from typing import NoReturn

from ripple_cov import __version__
from ripple_cov.app import run
from ripple_cov.errors import EXIT_UNEXPECTED, RippleError, UsageError
from ripple_cov.ir import EdgesMode, RunOptions
from ripple_cov.report import render

_MAX_MESSAGE = 300


class _Parser(argparse.ArgumentParser):
    """引数の誤りを、終了コード 2（E-001）のエラーにする。"""

    def error(self, message: str) -> NoReturn:
        raise UsageError(message)


def _positive_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"整数で指定してください: {value!r}") from exc
    if number < 1:
        raise argparse.ArgumentTypeError(f"1 以上の整数で指定してください: {value!r}")
    return number


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="ripple-cov",
        description="変更の波及先にある未テスト関数を、リスクの高い順に示します。出力は確認すべき候補で、品質の保証ではありません。",
    )
    parser.add_argument("--version", action="version", version=f"ripple-cov {__version__}")
    parser.add_argument(
        "--coverage",
        required=True,
        metavar="PATH",
        help="カバレッジレポート（Cobertura XML または LCOV。形式は中身で判定）",
    )
    parser.add_argument("--repo", metavar="PATH", help="解析対象のリポジトリ（既定: 現在のディレクトリの Git ルート）")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--base", metavar="REV", help="比較するリビジョン（既定: HEAD）")
    source.add_argument("--diff-file", metavar="PATH", help="保存した git diff --unified=0 の結果")
    parser.add_argument("--top", type=_positive_int, default=10, metavar="N", help="出力する件数（既定: 10）")
    parser.add_argument("--max-depth", type=_positive_int, default=5, metavar="N", help="探索の深さ（既定: 5）")
    parser.add_argument(
        "--edges",
        choices=[mode.value for mode in EdgesMode],
        default=EdgesMode.ALL.value,
        help="使う辺。direct は direct の辺だけ、all は heuristic を含める（既定: all）",
    )
    parser.add_argument("--exclude-unknown", action="store_true", help="カバレッジ情報が無い関数を順位表から外す")
    parser.add_argument(
        "--html",
        metavar="PATH",
        help="影響サブグラフを単一の HTML として書き込むパス（既存のファイルは上書き）",
    )
    return parser


def _git_toplevel(start: Path) -> Path:
    """`start` を含む Git リポジトリのルート。取得できなければ start 自身。"""
    try:
        completed = subprocess.run(
            ["git", "-C", str(start), "rev-parse", "--show-toplevel"],
            capture_output=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return start
    if completed.returncode != 0:
        return start
    text = completed.stdout.decode("utf-8", errors="replace").strip()
    return Path(text) if text else start


def _same_file(left: Path, right: Path) -> bool:
    """2つのパスが同じファイルを指すか。存在しなければ、解決したパスの一致で比べる。"""
    try:
        if left.exists() and right.exists():
            return left.samefile(right)
        return left.resolve() == right.resolve()
    except OSError:
        return False


def _resolve_html_path(args: argparse.Namespace) -> Path | None:
    """`--html` の制約を検証する（E-001）。"""
    if args.html is None:
        return None
    html_path = Path(args.html)
    if html_path.is_dir():
        raise UsageError(f"--html は既存のディレクトリを指定できません: {args.html}")
    if not html_path.resolve().parent.is_dir():
        raise UsageError(f"--html の親ディレクトリが存在しません: {args.html}")
    for other, name in ((args.coverage, "--coverage"), (args.diff_file, "--diff-file")):
        if other is not None and _same_file(html_path, Path(other)):
            raise UsageError(f"--html は {name} と同じファイルを指定できません: {args.html}")
    return html_path


def _resolve_options(args: argparse.Namespace) -> RunOptions:
    if args.repo is not None:
        repo_root = Path(args.repo)
        if not repo_root.is_dir():
            raise UsageError(f"--repo はディレクトリを指定してください: {args.repo}")
    else:
        repo_root = _git_toplevel(Path.cwd())
    html_path = _resolve_html_path(args)
    return RunOptions(
        repo_root=repo_root.resolve(),
        base=args.base if args.base is not None else (None if args.diff_file is not None else "HEAD"),
        diff_file=Path(args.diff_file) if args.diff_file is not None else None,
        coverage_path=Path(args.coverage),
        top_n=args.top,
        max_depth=args.max_depth,
        edges=EdgesMode(args.edges),
        exclude_unknown=args.exclude_unknown,
        html_path=html_path,
    )


def _configure_output() -> None:
    """標準出力・標準エラー出力を UTF-8、改行 LF にする（RIP-IF-001 の 2.2）。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", newline="\n")


def main(argv: Sequence[str] | None = None) -> int:
    _configure_output()
    try:
        args = build_parser().parse_args(argv)
        options = _resolve_options(args)
        execution = run(options)
    except RippleError as error:
        print(f"ERROR [{error.code}]: {error.message}", file=sys.stderr)
        return error.exit_code
    except SystemExit as exit_request:
        # --help / --version は argparse が出力して終了する
        return exit_request.code if isinstance(exit_request.code, int) else 0
    except Exception as error:  # noqa: BLE001 - 想定外のエラーは E-007 として報告する
        message = f"{error.__class__.__name__}: {error}"
        print(f"ERROR [E-007]: {message[:_MAX_MESSAGE]}", file=sys.stderr)
        return EXIT_UNEXPECTED

    for warning in execution.warnings:
        print(f"WARN [{warning.code}]: {warning.message}", file=sys.stderr)
    for line in render(execution.result, options):
        print(line)
    return 0

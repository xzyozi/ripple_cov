"""C-008 実行の組み立て。入力アダプタとコアをつなぐ（RIP-DD-001 の F-008）。"""

from __future__ import annotations

from dataclasses import dataclass

from ripple_cov.adapters import python_source
from ripple_cov.adapters.git_diff import fetch_diff, parse_diff, read_diff_file, validate_base
from ripple_cov.core.analysis import analyze
from ripple_cov.coverage_loader import load_coverage_file
from ripple_cov.html_report import render_html, write_html
from ripple_cov.ir import RunOptions, RunResult


@dataclass(frozen=True)
class Diagnostic:
    """標準エラー出力へ出す警告（E-005、E-006）。"""

    code: str
    message: str


@dataclass(frozen=True)
class Execution:
    result: RunResult
    warnings: tuple[Diagnostic, ...]


def run(options: RunOptions) -> Execution:
    """差分・ソース・カバレッジを読み、コアで解析する。"""
    if options.diff_file is not None:
        diff_text = read_diff_file(options.diff_file)
    else:
        base = options.base if options.base is not None else "HEAD"
        validate_base(base)
        diff_text = fetch_diff(options.repo_root, base)
    changes = parse_diff(diff_text)
    analysis = python_source.analyze(options.repo_root)
    coverage = load_coverage_file(options.coverage_path, options.repo_root)

    result = analyze(
        changes,
        analysis.symbols,
        analysis.edges,
        coverage,
        top_n=options.top_n,
        max_depth=options.max_depth,
        edges_mode=options.edges,
        exclude_unknown=options.exclude_unknown,
        skipped_files=[item.path for item in analysis.skipped],
    )
    if options.html_path is not None:
        write_html(options.html_path, render_html(result, options))
    warnings = tuple(Diagnostic(item.code, f"{item.path}: {item.reason}") for item in analysis.skipped)
    return Execution(result, warnings)

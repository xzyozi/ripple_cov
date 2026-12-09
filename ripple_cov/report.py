"""C-008 CLI出力（順位表の整形）。形式の正本は RIP-IF-001 の 4.1.2。"""

from __future__ import annotations

from ripple_cov.ir import Confidence, RunOptions, RunResult


def _condition_line(options: RunOptions, result: RunResult) -> str:
    summary = result.summary
    source = f"diff_file={options.diff_file}" if options.diff_file is not None else f"base={options.base}"
    flag = "true" if summary.excluded_unknown else "false"
    return (
        f"# 条件: {source} edges={summary.edges.value} max_depth={summary.max_depth} "
        f"top={summary.top_n} exclude_unknown={flag}"
    )


def render(result: RunResult, options: RunOptions) -> list[str]:
    """標準出力へ出す行（改行なし）を返す。時刻など実行ごとに変わる値は含めない。"""
    summary = result.summary
    lines = [
        _condition_line(options, result),
        f"# Seed: {len(summary.seeds)} 件",
        f"# 到達: {summary.reached_count} 件 / カバレッジ不明: {summary.unknown_count} 件",
    ]
    if summary.truncated:
        lines.append("# 注意: 探索を max_depth で打ち切りました（先に呼び出し元が残っています）")
    if any(entry.path_confidence is Confidence.HEURISTIC for entry in result.entries):
        lines.append("# 注意: heuristic の経路を含みます")
    if summary.skipped_files:
        lines.append(f"# 注意: 解析できずにスキップしたファイル: {len(summary.skipped_files)} 件")
    if not result.entries:
        reason = "Seed がありません" if not summary.seeds else "条件に合う関数がありません"
        lines.append(f"# 結果: 該当なし（{reason}）")
        return lines
    for entry in result.entries:
        cov = "不明" if entry.cov is None else f"{entry.cov:.3f}"
        columns = [
            str(entry.rank),
            f"{entry.risk:.4f}",
            str(entry.d),
            cov,
            str(entry.fan_in),
            entry.path_confidence.value,
            entry.symbol_id,
            f"{entry.start_line}-{entry.end_line}",
        ]
        lines.append("\t".join(columns))
        lines.append("  経路: " + " → ".join(entry.path))
    return lines

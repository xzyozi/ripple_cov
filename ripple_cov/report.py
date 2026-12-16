"""C-008 CLI出力（順位表の整形）。形式の正本は RIP-IF-001 の 4.1.2。

条件・注意の文言は、HTML 出力（html_report）と共有する。
"""

from __future__ import annotations

from ripple_cov.ir import Confidence, RunOptions, RunResult


def condition_text(options: RunOptions, result: RunResult) -> str:
    """実行条件の文言（`# 条件: ` に続く部分）。"""
    summary = result.summary
    source = f"diff_file={options.diff_file}" if options.diff_file is not None else f"base={options.base}"
    flag = "true" if summary.excluded_unknown else "false"
    return (
        f"{source} edges={summary.edges.value} max_depth={summary.max_depth} top={summary.top_n} exclude_unknown={flag}"
    )


def note_texts(result: RunResult) -> list[str]:
    """結果の限界を示す注意の文言（`# 注意: ` に続く部分）。"""
    summary = result.summary
    notes: list[str] = []
    if summary.truncated:
        notes.append("探索を max_depth で打ち切りました（先に呼び出し元が残っています）")
    if any(entry.path_confidence is Confidence.HEURISTIC for entry in result.entries):
        notes.append("heuristic の経路を含みます")
    if summary.skipped_files:
        notes.append(f"解析できずにスキップしたファイル: {len(summary.skipped_files)} 件")
    return notes


def empty_text(result: RunResult) -> str | None:
    """順位表が空のときの結果の文言（`# 結果: ` に続く部分）。空でなければ None。"""
    if result.entries:
        return None
    reason = "Seed がありません" if not result.summary.seeds else "条件に合う関数がありません"
    return f"該当なし（{reason}）"


def render(result: RunResult, options: RunOptions) -> list[str]:
    """標準出力へ出す行（改行なし）を返す。時刻など実行ごとに変わる値は含めない。"""
    summary = result.summary
    lines = [f"# 条件: {condition_text(options, result)}"]
    if options.html_path is not None:
        lines.append(f"# HTML: {options.html_path}")
    lines.append(f"# Seed: {len(summary.seeds)} 件")
    lines.append(f"# 到達: {summary.reached_count} 件 / カバレッジ不明: {summary.unknown_count} 件")
    lines.extend(f"# 注意: {note}" for note in note_texts(result))
    empty = empty_text(result)
    if empty is not None:
        lines.append(f"# 結果: {empty}")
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

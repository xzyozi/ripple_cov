"""C-011 HTML出力のテスト（TR-023〜TR-028）。

ブラウザでの表示と JavaScript の動作は、この環境では確認できない。ここでは、文字列としての構造と、
生成規則（配置、エスケープ、外部資源、書き込み）だけを検証する。
"""

from __future__ import annotations

import html
import json
import re
from pathlib import Path

import pytest

from ripple_cov import html_report
from ripple_cov.core.analysis import analyze
from ripple_cov.errors import OutputError
from ripple_cov.html_report import GAP_X, GAP_Y, MARGIN, NODE_H, NODE_W, SCRIPT, STYLE, render_html, write_html
from ripple_cov.ir import (
    ChangeRange,
    Confidence,
    DependencyEdge,
    EdgesMode,
    EdgeType,
    LineCoverage,
    RunOptions,
    RunResult,
    SymbolKind,
    SymbolNode,
)
from ripple_cov.report import render

C, B, A, X = "c.py::c", "b.py::b", "a.py::a", "x.py::x"


def _sym(file: str, name: str, start: int = 1, end: int = 2) -> SymbolNode:
    return SymbolNode(f"{file}::{name}", file, name, SymbolKind.FUNCTION, start, end)


def _edge(src: str, dst: str, confidence: Confidence = Confidence.DIRECT) -> DependencyEdge:
    return DependencyEdge(src, dst, EdgeType.CALL, confidence)


def _options(**kwargs: object) -> RunOptions:
    return RunOptions(Path("."), "HEAD", None, Path("coverage.xml"), **kwargs)  # type: ignore[arg-type]


def _lines(file: str, hits: tuple[int, int]) -> list[LineCoverage]:
    return [LineCoverage(file, 1, hits[0]), LineCoverage(file, 2, hits[1])]


def _chain() -> RunResult:
    """x → a → b → c（c が Seed）。x → a は heuristic。a は Cov 不明。"""
    symbols = [_sym("c.py", "c"), _sym("b.py", "b"), _sym("a.py", "a"), _sym("x.py", "x")]
    edges = [_edge(A, B), _edge(B, C), _edge(X, A, Confidence.HEURISTIC)]
    coverage = _lines("c.py", (1, 1)) + _lines("b.py", (1, 0)) + _lines("x.py", (0, 0))
    return analyze(
        [ChangeRange("c.py", 1, 1)],
        symbols,
        edges,
        coverage,
        top_n=10,
        max_depth=5,
        edges_mode=EdgesMode.ALL,
        exclude_unknown=False,
    )


def _wide() -> RunResult:
    """c を b が呼び、b を a と y が呼ぶ。a と y は同じ層（d = 2）に並ぶ。"""
    symbols = [_sym("c.py", "c"), _sym("b.py", "b"), _sym("a.py", "a"), _sym("y.py", "y")]
    edges = [_edge(A, B), _edge("y.py::y", B), _edge(B, C)]
    return analyze(
        [ChangeRange("c.py", 1, 1)],
        symbols,
        edges,
        _lines("c.py", (1, 1)),
        top_n=10,
        max_depth=5,
        edges_mode=EdgesMode.ALL,
        exclude_unknown=False,
    )


def _embedded(document: str) -> dict[str, object]:
    match = re.search(r'<script type="application/json" id="ripple-data">(.*?)</script>', document, re.S)
    assert match is not None
    loaded: dict[str, object] = json.loads(match.group(1))
    return loaded


# --- 配置（TR-023） ----------------------------------------------------------


def test_layout_places_layers_by_d_with_seed_at_left() -> None:
    document = render_html(_chain(), _options())
    rects = [(int(x), int(y)) for x, y in re.findall(r'<rect x="(\d+)" y="(\d+)"', document)]
    # ノードの並びは d の昇順。各層に1つなので、y はすべて余白
    assert rects == [(MARGIN + d * (NODE_W + GAP_X), MARGIN) for d in range(4)]
    width = 2 * MARGIN + 4 * NODE_W + 3 * GAP_X
    height = 2 * MARGIN + NODE_H
    assert f'<svg id="graph" width="{width}" height="{height}" viewBox="0 0 {width} {height}"' in document


def test_layout_stacks_nodes_in_a_layer_in_ranking_order() -> None:
    result = _wide()
    document = render_html(result, _options())
    nodes = result.subgraph.nodes
    layer = [node.symbol_id for node in nodes if node.d == 2]
    assert len(layer) == 2
    ys = {
        node.symbol_id: y
        for node, (_x, y) in zip(nodes, [(int(x), int(y)) for x, y in re.findall(r'<rect x="(\d+)" y="(\d+)"', document)])
    }
    assert [ys[symbol_id] for symbol_id in layer] == [MARGIN, MARGIN + NODE_H + GAP_Y]
    # 層の中の順序は、順位表の順序（risk の降順、同点は file、name の順）と一致する
    ranked = [entry.symbol_id for entry in result.entries if entry.symbol_id in layer]
    assert layer == ranked
    height = 2 * MARGIN + 2 * NODE_H + GAP_Y
    assert f'height="{height}"' in document


def test_edge_geometry_runs_from_caller_left_to_callee_right() -> None:
    document = render_html(_chain(), _options())
    x_b = MARGIN + 1 * (NODE_W + GAP_X)
    x1, y1 = x_b, MARGIN + NODE_H // 2
    x2, y2 = MARGIN + NODE_W, MARGIN + NODE_H // 2
    xm = (x1 + x2) // 2
    assert f'<path d="M{x1} {y1} C{xm} {y1} {xm} {y2} {x2} {y2}"/>' in document
    assert f'<polygon points="{x2},{y2} {x2 + 8},{y2 - 4} {x2 + 8},{y2 + 4}"/>' in document


def test_classes_for_seed_unknown_heuristic_and_risk_buckets() -> None:
    result = _chain()
    document = render_html(result, _options())
    groups = dict(re.findall(r'<g class="(node [^"]*)" id="(n\d+)"', document))
    by_index = {index: classes for classes, index in groups.items()}
    nodes = result.subgraph.nodes
    for index, node in enumerate(nodes):
        classes = by_index[f"n{index}"].split()
        assert ("seed" in classes) is node.is_seed
        assert ("unknown" in classes) is node.cov_unknown
        assert ("ranked" in classes) is (node.rank is not None)
        assert sum(1 for name in classes if re.fullmatch(r"r[0-3]", name)) == 1
    top = max(range(len(nodes)), key=lambda i: nodes[i].risk)
    assert "r3" in by_index[f"n{top}"].split()
    heuristic_edges = re.findall(r'<g class="(edge heuristic[^"]*)"', document)
    assert len(heuristic_edges) == 1  # x → a だけ
    assert 'class="edge direct touch-unknown"' in document  # a（Cov 不明）につながる direct の辺


def test_nodes_carry_path_ids_and_edges_carry_endpoints() -> None:
    document = render_html(_chain(), _options())
    assert 'id="n3" data-path="n3 n2 n1 n0"' in document  # x の path: x → a → b → c
    assert 'data-from="n3" data-to="n2"' in document
    assert 'id="n0" data-path="n0"' in document


def test_single_bucket_when_all_risks_are_zero() -> None:
    symbols = [_sym("c.py", "c")]
    result = analyze(
        [ChangeRange("c.py", 1, 1)],
        symbols,
        [],
        _lines("c.py", (1, 1)),
        top_n=10,
        max_depth=5,
        edges_mode=EdgesMode.ALL,
        exclude_unknown=False,
    )
    document = render_html(result, _options())
    assert 'class="node r0 seed ranked"' in document


# --- エスケープ（TR-024） ----------------------------------------------------


def _hostile() -> RunResult:
    name = '<img src=x onerror=alert(1)>"\'&</script><script>alert(2)</script>\u2028'
    file = 'a"><svg onload=alert(3)>.py'
    symbols = [
        SymbolNode(f"{file}::{name}", file, name, SymbolKind.FUNCTION, 1, 2),
        _sym("b.py", "b"),
    ]
    edges = [_edge("b.py::b", f"{file}::{name}")]
    return analyze(
        [ChangeRange(file, 1, 1)],
        symbols,
        edges,
        [],
        top_n=10,
        max_depth=5,
        edges_mode=EdgesMode.ALL,
        exclude_unknown=False,
    )


def test_hostile_names_never_appear_in_executable_form() -> None:
    result = _hostile()
    document = render_html(result, _options())
    for forbidden in ("<img src=x", "<svg onload", 'onerror=alert(1)>"', "alert(2)</script>"):
        assert forbidden not in document
    # U+2028 は、スクリプトとして解釈される埋め込みデータの中では、エスケープされている
    embedded = re.search(r'<script type="application/json" id="ripple-data">(.*?)</script>', document, re.S)
    assert embedded is not None
    assert "\u2028" not in embedded.group(1)
    assert "\\u2028" in embedded.group(1)
    # 実行されるスクリプトは、データ用と固定のものの2つだけ
    assert document.count("<script") == 2
    assert document.count("</script>") == 2
    assert "&lt;img src=x onerror=alert(1)&gt;" in document


def test_embedded_json_round_trips_hostile_values() -> None:
    result = _hostile()
    document = render_html(result, _options())
    data = _embedded(document)
    expected = result.entries[0].name
    entries = data["entries"]
    assert isinstance(entries, list)
    assert entries[0]["name"] == expected
    subgraph = data["subgraph"]
    assert isinstance(subgraph, dict)
    assert subgraph["nodes"][0]["name"] == expected
    assert set(data) == {"conditions", "summary", "entries", "subgraph"}


def test_embedded_json_uses_unicode_escapes_for_dangerous_characters() -> None:
    text = html_report.embedded_json({"v": "<>&\u2028\u2029"})
    assert text == '{"v":"\\u003c\\u003e\\u0026\\u2028\\u2029"}'
    assert json.loads(text) == {"v": "<>&\u2028\u2029"}


def test_lone_surrogates_are_replaced() -> None:
    name = "bad\ud800name"
    symbols = [SymbolNode(f"a.py::{name}", "a.py", name, SymbolKind.FUNCTION, 1, 2)]
    result = analyze(
        [ChangeRange("a.py", 1, 1)],
        symbols,
        [],
        [],
        top_n=10,
        max_depth=5,
        edges_mode=EdgesMode.ALL,
        exclude_unknown=False,
    )
    document = render_html(result, _options())
    document.encode("utf-8")  # 例外にならない
    assert "bad\ufffdname" in document


# --- 外部資源（TR-025） ------------------------------------------------------


def test_no_external_resources() -> None:
    document = render_html(_chain(), _options())
    for forbidden in ("http://", "https://", "<link", "<img", "src=", "href=", "@import", "url(", "xmlns", "<iframe"):
        assert forbidden not in document, forbidden
    assert "style=" not in document  # style 属性は CSP のハッシュで許可できない
    assert "http" not in SCRIPT
    assert "url(" not in STYLE


def test_csp_hashes_match_style_and_script_bodies() -> None:
    import base64
    import hashlib

    document = render_html(_chain(), _options())
    meta = re.search(r'<meta http-equiv="Content-Security-Policy" content="([^"]*)">', document)
    assert meta is not None
    csp = meta.group(1)
    style = re.search(r"<style>(.*?)</style>", document, re.S)
    script = re.search(r"<script>(.*?)</script>", document, re.S)
    assert style is not None
    assert script is not None

    def digest(text: str) -> str:
        return "sha256-" + base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode("ascii")

    assert f"script-src '{digest(script.group(1))}'" in csp
    assert f"style-src '{digest(style.group(1))}'" in csp
    assert csp.startswith("default-src 'none';")
    assert "base-uri 'none'" in csp
    assert "form-action 'none'" in csp
    assert "unsafe-inline" not in csp


# --- 冪等性・形式（TR-026） --------------------------------------------------


def test_output_is_deterministic_lf_without_bom() -> None:
    first = render_html(_chain(), _options())
    second = render_html(_chain(), _options())
    assert first == second
    assert "\r" not in first
    assert not first.startswith("\ufeff")
    assert first.endswith("</html>\n")
    assert first.startswith("<!DOCTYPE html>\n")


def test_empty_result_is_a_valid_document_with_message() -> None:
    result = analyze(
        [ChangeRange("zzz.py", 1, 1)],
        [_sym("a.py", "a")],
        [],
        [],
        top_n=10,
        max_depth=5,
        edges_mode=EdgesMode.ALL,
        exclude_unknown=False,
    )
    document = render_html(result, _options())
    assert "該当なし（Seed がありません）" in document
    assert "<svg" not in document
    assert "<tbody>\n</tbody>" in document
    assert document.count("<table>") == 1
    assert _embedded(document)["entries"] == []


# --- 表・注意（TR-027） ------------------------------------------------------


def test_table_matches_text_output() -> None:
    result = _chain()
    options = _options()
    document = render_html(result, options)
    rows = re.findall(r"<tr(?: class=\"[^\"]*\")?>((?:<td>.*?</td>)+)</tr>", document)
    assert len(rows) == len(result.entries)
    text_rows = [line.split("\t") for line in render(result, options) if "\t" in line]
    paths = [line[len("  経路: ") :] for line in render(result, options) if line.startswith("  経路: ")]
    for cells_html, text_cells, path in zip(rows, text_rows, paths, strict=True):
        cells = [html.unescape(cell) for cell in re.findall(r"<td>(.*?)</td>", cells_html)]
        assert cells[:8] == text_cells
        assert cells[8] == path


def test_notes_and_distinctions_are_visible() -> None:
    document = render_html(_chain(), _options())
    assert "注意: heuristic の経路を含みます" in document
    assert '<tr class="unknown">' in document or '<tr class="unknown heuristic">' in document
    assert "<td>heuristic</td>" in document
    assert "<td>不明</td>" in document


def test_conditions_are_shown() -> None:
    document = render_html(_chain(), _options())
    assert "条件: base=HEAD edges=all max_depth=5 top=10 exclude_unknown=false" in document
    data = _embedded(document)
    assert data["conditions"] == {
        "base": "HEAD",
        "diff_file": None,
        "edges": "all",
        "max_depth": 5,
        "top_n": 10,
        "exclude_unknown": False,
    }


def test_script_is_fixed_and_only_toggles_classes() -> None:
    document = render_html(_chain(), _options())
    assert f"<script>{SCRIPT}</script>" in document
    for allowed in ("classList", "hide-heuristic", "hide-unknown", "data-path", "data-from", "data-to"):
        assert allowed in SCRIPT
    for forbidden in ("innerHTML", "eval(", "fetch(", "XMLHttpRequest", "document.write", "setAttribute"):
        assert forbidden not in SCRIPT


# --- 書き込み（TR-028） ------------------------------------------------------


def test_write_html_writes_utf8_lf_and_leaves_no_temp(tmp_path: Path) -> None:
    target = tmp_path / "out.html"
    write_html(target, "<p>日本語</p>\n行2\n")
    assert target.read_bytes() == "<p>日本語</p>\n行2\n".encode("utf-8")
    assert [path.name for path in tmp_path.iterdir()] == ["out.html"]


def test_write_html_overwrites_existing_file(tmp_path: Path) -> None:
    target = tmp_path / "out.html"
    target.write_bytes(b"old")
    write_html(target, "new")
    assert target.read_bytes() == b"new"


def test_failed_replace_keeps_existing_file_and_removes_temp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "out.html"
    target.write_bytes(b"old")

    def fail(_src: object, _dst: object) -> None:
        raise PermissionError("denied")

    monkeypatch.setattr(html_report.os, "replace", fail)
    with pytest.raises(OutputError) as error:
        write_html(target, "new")
    assert error.value.code == "E-008"
    assert error.value.exit_code == 4
    assert target.read_bytes() == b"old"
    assert [path.name for path in tmp_path.iterdir()] == ["out.html"]


def test_write_to_missing_directory_is_e008(tmp_path: Path) -> None:
    with pytest.raises(OutputError):
        write_html(tmp_path / "missing" / "out.html", "x")

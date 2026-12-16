"""C-011 HTML出力（RIP-DD-001 の F-012、RIP-IF-001 の IF-002）。

RunResult だけを見て、単一の HTML 文書（SVG の図、順位表、埋め込みデータ）を文字列として作る。
配置は Python で計算し、JavaScript はクラスの付け外しだけを行う。外部の資源は読み込まない。
時刻や乱数を使わず、同じ入力から同じ文字列を返す。
"""

from __future__ import annotations

import base64
from dataclasses import fields, is_dataclass
from enum import Enum
import hashlib
import html
import json
import math
import os
from pathlib import Path
import tempfile
from typing import Any

from ripple_cov.errors import OutputError
from ripple_cov.ir import RunOptions, RunResult, SubGraphEdge, SubGraphNode
from ripple_cov.report import condition_text, empty_text, note_texts

# 配置の定数（SVG の座標。RIP-DD-001 の 3.2「配置」）
NODE_W = 240
NODE_H = 48
GAP_X = 96
GAP_Y = 16
MARGIN = 24
_NAME_LIMIT = 26
_ARROW = 8
_ROUND_DIGITS = 9
_BUCKETS = 4

STYLE = (
    "body{font-family:sans-serif;margin:16px;color:#222}"
    "h1{font-size:20px}"
    ".cond{color:#555}"
    ".notes li{color:#8a4b00}"
    "#controls label{margin-right:16px}"
    "svg{border:1px solid #ccc;background:#fff;max-width:100%}"
    ".node rect{stroke:#555;stroke-width:1.5;fill:#fff;cursor:pointer}"
    ".node.r0 rect{fill:#f5f5f5}"
    ".node.r1 rect{fill:#ffe9a8}"
    ".node.r2 rect{fill:#ffb870}"
    ".node.r3 rect{fill:#f27d72}"
    ".node.seed rect{stroke-width:4}"
    ".node.unknown rect{stroke-dasharray:2 3;stroke-width:3}"
    ".node text{font-size:12px;fill:#111;pointer-events:none}"
    ".edge path{fill:none;stroke:#666;stroke-width:1.5}"
    ".edge polygon{fill:#666}"
    ".edge.heuristic path{stroke-dasharray:6 4}"
    ".node.hl rect{stroke:#0050d0;stroke-width:4}"
    ".edge.hl path{stroke:#0050d0;stroke-width:3}"
    ".edge.hl polygon{fill:#0050d0}"
    ".hide-heuristic .edge.heuristic{display:none}"
    ".hide-unknown .node.unknown,.hide-unknown .edge.touch-unknown,.hide-unknown tr.unknown{display:none}"
    "table{border-collapse:collapse;margin-top:16px}"
    "th,td{border:1px solid #ccc;padding:2px 8px;font-size:13px;text-align:left}"
)

# 固定の JavaScript。クラスの付け外しだけを行い、描画も配置もしない。
SCRIPT = (
    "(function(){"
    'var view=document.getElementById("view");'
    'var controls=document.getElementById("controls");'
    "function add(label,cls){"
    'var l=document.createElement("label");'
    'var i=document.createElement("input");'
    'i.type="checkbox";i.checked=true;'
    'i.addEventListener("change",function(){'
    "if(i.checked){view.classList.remove(cls);}else{view.classList.add(cls);}"
    "});"
    "l.appendChild(i);"
    'l.appendChild(document.createTextNode(" "+label));'
    "controls.appendChild(l);"
    "}"
    'add("heuristic の辺を表示","hide-heuristic");'
    'add("Cov 不明の関数を表示","hide-unknown");'
    "var selected=null;"
    "function clearAll(){"
    'var h=view.querySelectorAll(".hl");'
    'for(var k=0;k<h.length;k++){h[k].classList.remove("hl");}'
    "}"
    "function pick(node){"
    "var was=selected===node.id;"
    "clearAll();selected=null;"
    "if(was){return;}"
    "selected=node.id;"
    'var path=node.getAttribute("data-path").split(" ");'
    "for(var k=0;k<path.length;k++){"
    "var n=document.getElementById(path[k]);"
    'if(n){n.classList.add("hl");}'
    "if(k+1<path.length){"
    "var e=view.querySelector('.edge[data-from=\"'+path[k]+'\"][data-to=\"'+path[k+1]+'\"]');"
    'if(e){e.classList.add("hl");}'
    "}"
    "}"
    "}"
    'var nodes=view.querySelectorAll(".node");'
    "for(var j=0;j<nodes.length;j++){"
    "(function(node){node.addEventListener('click',function(){pick(node);});})(nodes[j]);"
    "}"
    "})();"
)


def _digest(text: str) -> str:
    return "sha256-" + base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode("ascii")


def csp_content() -> str:
    """外部への読み込みを禁止する CSP。実行を許すのは、固定のスクリプトとスタイルだけ（ハッシュで指定）。"""
    return (
        f"default-src 'none'; script-src '{_digest(SCRIPT)}'; style-src '{_digest(STYLE)}'; "
        "base-uri 'none'; form-action 'none'"
    )


def _e(value: object) -> str:
    """要素の本文・属性値のためのエスケープ（& < > " '）。"""
    return html.escape(str(value), quote=True)


def _plain(value: Any) -> Any:
    """DTO を、JSON にできる辞書・配列・値にする（項目の順序は DTO の定義順）。"""
    if isinstance(value, Enum):
        return value.value
    if is_dataclass(value) and not isinstance(value, type):
        return {field.name: _plain(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, (tuple, list)):
        return [_plain(item) for item in value]
    if isinstance(value, Path):
        return str(value)
    return value


def embedded_json(data: object) -> str:
    """`<script>` の中に埋め込める JSON。`<`、`>`、`&`、U+2028、U+2029 を `\\u` 形式にする。"""
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return (
        text.replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _risk_buckets(nodes: tuple[SubGraphNode, ...]) -> list[int]:
    risks = [round(node.risk, _ROUND_DIGITS) for node in nodes]
    top = max(risks, default=0.0)
    if top <= 0:
        return [0 for _ in nodes]
    return [min(_BUCKETS - 1, math.floor(_BUCKETS * risk / top)) for risk in risks]


def _label(name: str) -> str:
    return name if len(name) <= _NAME_LIMIT else name[: _NAME_LIMIT - 1] + "…"


def _position(nodes: tuple[SubGraphNode, ...]) -> list[tuple[int, int]]:
    """層（= d）ごとに上から順に並べた座標（x, y）。nodes の順序を層の中の順序とする。"""
    rows: dict[int, int] = {}
    positions: list[tuple[int, int]] = []
    for node in nodes:
        row = rows.get(node.d, 0)
        rows[node.d] = row + 1
        positions.append((MARGIN + node.d * (NODE_W + GAP_X), MARGIN + row * (NODE_H + GAP_Y)))
    return positions


def _render_node(index: int, node: SubGraphNode, bucket: int, x: int, y: int, ids: dict[str, str]) -> str:
    classes = ["node", f"r{bucket}"]
    if node.is_seed:
        classes.append("seed")
    if node.cov_unknown:
        classes.append("unknown")
    classes.append("ranked" if node.rank is not None else "extra")
    rank = "-" if node.rank is None else str(node.rank)
    cov = "不明" if node.cov is None else f"{node.cov:.3f}"
    data_path = " ".join(ids[symbol_id] for symbol_id in node.path if symbol_id in ids)
    title = f"{node.symbol_id} L{node.start_line}-{node.end_line} {node.path_confidence.value}"
    line2 = f"#{rank} R{node.risk:.4f} d{node.d} Cov{cov}"
    return (
        f'<g class="{" ".join(classes)}" id="n{index}" data-path="{data_path}">'
        f"<title>{_e(title)}</title>"
        f'<rect x="{x}" y="{y}" width="{NODE_W}" height="{NODE_H}" rx="4"/>'
        f'<text x="{x + 8}" y="{y + 20}">{_e(_label(node.name))}</text>'
        f'<text x="{x + 8}" y="{y + 38}">{_e(line2)}</text>'
        "</g>"
    )


def _render_edge(
    edge: SubGraphEdge,
    nodes: tuple[SubGraphNode, ...],
    positions: list[tuple[int, int]],
    ids: dict[str, str],
    slot: dict[str, int],
) -> str:
    src, dst = slot[edge.src_id], slot[edge.dst_id]
    x1, y1 = positions[src][0], positions[src][1] + NODE_H // 2
    x2, y2 = positions[dst][0] + NODE_W, positions[dst][1] + NODE_H // 2
    xm = (x1 + x2) // 2
    classes = ["edge", edge.confidence.value]
    if nodes[src].cov_unknown or nodes[dst].cov_unknown:
        classes.append("touch-unknown")
    arrow = f"{x2},{y2} {x2 + _ARROW},{y2 - _ARROW // 2} {x2 + _ARROW},{y2 + _ARROW // 2}"
    return (
        f'<g class="{" ".join(classes)}" data-from="{ids[edge.src_id]}" data-to="{ids[edge.dst_id]}">'
        f'<path d="M{x1} {y1} C{xm} {y1} {xm} {y2} {x2} {y2}"/>'
        f'<polygon points="{arrow}"/>'
        "</g>"
    )


def _render_svg(result: RunResult) -> list[str]:
    nodes = result.subgraph.nodes
    if not nodes:
        return []
    positions = _position(nodes)
    ids = {node.symbol_id: f"n{index}" for index, node in enumerate(nodes)}
    slot = {node.symbol_id: index for index, node in enumerate(nodes)}
    buckets = _risk_buckets(nodes)
    max_d = max(node.d for node in nodes)
    layer_sizes: dict[int, int] = {}
    for node in nodes:
        layer_sizes[node.d] = layer_sizes.get(node.d, 0) + 1
    rows = max(layer_sizes.values())
    width = 2 * MARGIN + (max_d + 1) * NODE_W + max_d * GAP_X
    height = 2 * MARGIN + rows * NODE_H + (rows - 1) * GAP_Y
    parts = [
        f'<svg id="graph" width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
        'role="img" aria-label="影響サブグラフ">'
    ]
    parts.extend(_render_edge(edge, nodes, positions, ids, slot) for edge in result.subgraph.edges)
    parts.extend(
        _render_node(index, node, buckets[index], positions[index][0], positions[index][1], ids)
        for index, node in enumerate(nodes)
    )
    parts.append("</svg>")
    return parts


_COLUMNS = ("順位", "Risk", "d", "Cov", "FanIn", "信頼度", "関数", "行範囲", "経路")


def _render_table(result: RunResult) -> list[str]:
    parts = ["<table>", "<thead><tr>" + "".join(f"<th>{name}</th>" for name in _COLUMNS) + "</tr></thead>", "<tbody>"]
    for entry in result.entries:
        classes = []
        if entry.cov_unknown:
            classes.append("unknown")
        if entry.path_confidence.value == "heuristic":
            classes.append("heuristic")
        cov = "不明" if entry.cov is None else f"{entry.cov:.3f}"
        cells = [
            str(entry.rank),
            f"{entry.risk:.4f}",
            str(entry.d),
            cov,
            str(entry.fan_in),
            entry.path_confidence.value,
            entry.symbol_id,
            f"{entry.start_line}-{entry.end_line}",
            " → ".join(entry.path),
        ]
        class_attr = f' class="{" ".join(classes)}"' if classes else ""
        parts.append(f"<tr{class_attr}>" + "".join(f"<td>{_e(cell)}</td>" for cell in cells) + "</tr>")
    parts.extend(["</tbody>", "</table>"])
    return parts


def _sanitize(text: str) -> str:
    """UTF-8 にできない文字（孤立サロゲート）を U+FFFD に置き換える。"""
    return "".join("\ufffd" if 0xD800 <= ord(char) <= 0xDFFF else char for char in text)


def render_html(result: RunResult, options: RunOptions) -> str:
    """RunResult から、単一の HTML 文書を作る。"""
    summary = result.summary
    notes = [f"注意: {note}" for note in note_texts(result)]
    empty = empty_text(result)
    if empty is not None:
        notes.append(f"結果: {empty}")
    data = {
        "conditions": {
            "base": options.base,
            "diff_file": None if options.diff_file is None else str(options.diff_file),
            "edges": summary.edges.value,
            "max_depth": summary.max_depth,
            "top_n": summary.top_n,
            "exclude_unknown": summary.excluded_unknown,
        },
        "summary": _plain(summary),
        "entries": _plain(result.entries),
        "subgraph": _plain(result.subgraph),
    }
    lines = [
        "<!DOCTYPE html>",
        '<html lang="ja">',
        "<head>",
        '<meta charset="utf-8">',
        f'<meta http-equiv="Content-Security-Policy" content="{csp_content()}">',
        "<title>ripple_cov 影響サブグラフ</title>",
        f"<style>{STYLE}</style>",
        "</head>",
        "<body>",
        "<h1>ripple_cov 影響サブグラフ</h1>",
        f'<p class="cond">条件: {_e(condition_text(options, result))}</p>',
        f'<p class="cond">Seed: {len(summary.seeds)} 件 / 到達: {summary.reached_count} 件 / '
        f"カバレッジ不明: {summary.unknown_count} 件</p>",
    ]
    if notes:
        lines.append('<ul class="notes">' + "".join(f"<li>{_e(note)}</li>" for note in notes) + "</ul>")
    lines.append('<div id="controls"></div>')
    lines.append('<main id="view">')
    lines.extend(_render_svg(result))
    lines.extend(_render_table(result))
    lines.append("</main>")
    lines.append(f'<script type="application/json" id="ripple-data">{embedded_json(data)}</script>')
    lines.append(f"<script>{SCRIPT}</script>")
    lines.extend(["</body>", "</html>", ""])
    return _sanitize("\n".join(lines))


def write_html(path: Path, text: str) -> None:
    """一時ファイルに書いてから、指定のパスへ置き換える（失敗しても、既存のファイルを壊さない）。"""
    temp_path: str | None = None
    try:
        handle = tempfile.NamedTemporaryFile(  # noqa: SIM115 - 置き換えのため delete=False で自前で閉じる
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        )
        temp_path = handle.name
        with handle:
            handle.write(text)
        os.replace(temp_path, path)
        temp_path = None
    except OSError as exc:
        raise OutputError(f"HTML を書き込めません: {path}（{exc.__class__.__name__}）") from exc
    finally:
        if temp_path is not None:
            try:
                os.unlink(temp_path)
            except OSError:
                pass

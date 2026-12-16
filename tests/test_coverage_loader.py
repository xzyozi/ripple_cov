"""カバレッジ形式の判定と、アダプタの差し替え（TR-019、TR-020）。"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from ripple_cov.core.analysis import analyze
from ripple_cov.coverage_loader import CoverageFormat, detect_format, load_coverage_file
from ripple_cov.errors import CoverageError
from ripple_cov.ir import ChangeRange, DependencyEdge, EdgesMode, EdgeType, Confidence, SymbolKind, SymbolNode

COBERTURA = (
    '<?xml version="1.0" ?><coverage><sources><source>{root}</source></sources>'
    "<packages><package name='p'><classes>"
    '<class filename="a.py" name="x"><methods/><lines>'
    '<line number="1" hits="1"/><line number="2" hits="0"/>'
    "</lines></class></classes></package></packages></coverage>"
)
LCOV = "TN:\nSF:a.py\nDA:1,1\nDA:2,0\nend_of_record\n"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("<?xml version='1.0'?><coverage/>", CoverageFormat.COBERTURA),
        ("\n  \t<coverage/>", CoverageFormat.COBERTURA),
        ("SF:a.py\nDA:1,1\nend_of_record\n", CoverageFormat.LCOV),
        ("TN:\r\nSF:a.py\r\nDA:1,1\r\nend_of_record\r\n", CoverageFormat.LCOV),
    ],
)
def test_detect_format(text: str, expected: CoverageFormat) -> None:
    assert detect_format(text) is expected


@pytest.mark.parametrize("text", ["", "   \n", "hello\nworld\n", "TN:\nDA:1,1\n", "XSF:a.py\n"])
def test_detect_format_rejects_unknown(text: str) -> None:
    with pytest.raises(CoverageError) as error:
        detect_format(text)
    assert error.value.code == "E-004"


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.py").write_bytes(b"x = 1\ny = 2\n")
    return repo


def test_load_coverage_file_ignores_extension_and_bom(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    xml = tmp_path / "report.info"  # 拡張子と形式が一致しない
    xml.write_bytes(("\ufeff" + COBERTURA.format(root=repo)).encode("utf-8"))
    lcov = tmp_path / "coverage.xml"
    lcov.write_bytes(LCOV.encode("utf-8"))
    expected = [(("a.py", 1), 1), (("a.py", 2), 0)]
    for path in (xml, lcov):
        loaded = load_coverage_file(path, repo)
        assert [((c.file, c.line), c.hits) for c in loaded] == expected


def test_load_coverage_file_rejects_empty_unknown_and_missing(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    for name, data in (("empty", b""), ("junk", b"not a coverage file\n")):
        path = tmp_path / name
        path.write_bytes(data)
        with pytest.raises(CoverageError):
            load_coverage_file(path, repo)
    with pytest.raises(CoverageError):
        load_coverage_file(tmp_path / "missing", repo)


def test_non_utf8_xml_is_still_detected_as_cobertura(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    path = tmp_path / "coverage.xml"
    body = COBERTURA.format(root=repo).replace('<?xml version="1.0" ?>', '<?xml version="1.0" encoding="iso-8859-1"?>')
    path.write_bytes(body.encode("iso-8859-1"))
    assert [c.line for c in load_coverage_file(path, repo)] == [1, 2]


def test_cobertura_and_lcov_give_the_same_result(tmp_path: Path) -> None:
    """同じカバレッジ内容なら、形式が違っても同じ RunResult になる（REQ-F08、コアは形式を知らない）。"""
    repo = _repo(tmp_path)
    xml = tmp_path / "coverage.xml"
    xml.write_bytes(COBERTURA.format(root=repo).encode("utf-8"))
    lcov = tmp_path / "lcov.info"
    lcov.write_bytes(LCOV.encode("utf-8"))
    symbols = [
        SymbolNode("a.py::f", "a.py", "f", SymbolKind.FUNCTION, 1, 2),
        SymbolNode("b.py::g", "b.py", "g", SymbolKind.FUNCTION, 1, 2),
    ]
    edges = [DependencyEdge("b.py::g", "a.py::f", EdgeType.CALL, Confidence.DIRECT)]
    results = [
        analyze(
            [ChangeRange("a.py", 1, 1)],
            symbols,
            edges,
            load_coverage_file(path, repo),
            top_n=10,
            max_depth=5,
            edges_mode=EdgesMode.ALL,
            exclude_unknown=False,
        )
        for path in (xml, lcov)
    ]
    assert results[0] == results[1]
    assert [entry.symbol_id for entry in results[0].entries] == ["a.py::f", "b.py::g"]


def test_core_does_not_import_adapters_or_outputs() -> None:
    """コアは入力アダプタ・出力アダプタ・組み立てを import しない（NFR-003）。"""
    core_dir = Path(__file__).resolve().parent.parent / "ripple_cov" / "core"
    forbidden = (
        "ripple_cov.adapters",
        "ripple_cov.report",
        "ripple_cov.html_report",
        "ripple_cov.cli",
        "ripple_cov.app",
        "ripple_cov.coverage_loader",
    )
    sources = sorted(core_dir.glob("*.py"))
    assert sources
    for source in sources:
        tree = ast.parse(source.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module is not None:
                names = [node.module]
            for name in names:
                assert not name.startswith(forbidden), f"{source.name} が {name} を import している"

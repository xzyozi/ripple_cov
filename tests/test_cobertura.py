"""C-003 Coberturaアダプタのテスト（TR-006）。"""

from __future__ import annotations

from pathlib import Path

import pytest

from ripple_cov.adapters.cobertura import load_coverage
from ripple_cov.errors import CoverageError
from ripple_cov.ir import LineCoverage


def _xml(sources: list[str], classes: str, root_tag: str = "coverage") -> str:
    source_xml = "".join(f"<source>{source}</source>" for source in sources)
    return (
        '<?xml version="1.0" ?>'
        f"<{root_tag}><sources>{source_xml}</sources>"
        f"<packages><package name='p'><classes>{classes}</classes></package></packages></{root_tag}>"
    )


def _class(filename: str, lines: list[tuple[int, int]]) -> str:
    body = "".join(f'<line number="{number}" hits="{hits}"/>' for number, hits in lines)
    return f'<class filename="{filename}" name="x"><methods/><lines>{body}</lines></class>'


def _touch(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x = 1\n")


def test_resolves_paths_against_source_and_sorts(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _touch(repo / "src" / "pkg" / "m.py")
    _touch(repo / "other.py")
    xml = _xml(
        [str(repo / "src")],
        _class("pkg/m.py", [(2, 0), (1, 1)]) + _class("other.py", [(5, 2)]),
    )
    cov = tmp_path / "coverage.xml"
    cov.write_bytes(xml.encode("utf-8"))
    assert load_coverage(cov, repo) == [
        LineCoverage("other.py", 5, 2),
        LineCoverage("src/pkg/m.py", 1, 1),
        LineCoverage("src/pkg/m.py", 2, 0),
    ]


def test_duplicate_lines_are_summed(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _touch(repo / "m.py")
    xml = _xml([], _class("m.py", [(1, 2)]) + _class("m.py", [(1, 3), (2, 0)]))
    cov = tmp_path / "c.xml"
    cov.write_bytes(xml.encode("utf-8"))
    assert load_coverage(cov, repo) == [LineCoverage("m.py", 1, 5), LineCoverage("m.py", 2, 0)]


def test_files_outside_repo_or_missing_are_ignored(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    elsewhere = tmp_path / "elsewhere"
    _touch(repo / "in.py")
    _touch(elsewhere / "out.py")
    xml = _xml(
        [str(elsewhere)],
        _class("out.py", [(1, 1)]) + _class("../elsewhere/out.py", [(1, 1)]) + _class("gone.py", [(1, 1)]) + _class("in.py", [(1, 1)]),
    )
    cov = tmp_path / "c.xml"
    cov.write_bytes(xml.encode("utf-8"))
    assert load_coverage(cov, repo) == [LineCoverage("in.py", 1, 1)]


@pytest.mark.parametrize(
    "content",
    [
        b"<coverage><unclosed>",
        b"<other/>",
        _xml([], _class("m.py", [])).replace("coverage", "report").encode("utf-8"),
        b'<coverage><packages><package><classes><class filename="m.py"><lines><line number="x" hits="1"/></lines></class>'
        b"</classes></package></packages></coverage>",
        b'<coverage><packages><package><classes><class filename="m.py"><lines><line number="1" hits="-1"/></lines></class>'
        b"</classes></package></packages></coverage>",
    ],
)
def test_invalid_coverage_raises(tmp_path: Path, content: bytes) -> None:
    repo = tmp_path / "repo"
    _touch(repo / "m.py")
    cov = tmp_path / "c.xml"
    cov.write_bytes(content)
    with pytest.raises(CoverageError):
        load_coverage(cov, repo)


def test_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(CoverageError):
        load_coverage(tmp_path / "none.xml", tmp_path)

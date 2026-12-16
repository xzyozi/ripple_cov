"""C-009 LCOVアダプタのテスト（TR-017、TR-018）。実ツールの出力ではなく、手書きのサンプルで検証する。"""

from __future__ import annotations

from pathlib import Path

import pytest

from ripple_cov.adapters.lcov import load_lcov, parse_lcov
from ripple_cov.errors import CoverageError
from ripple_cov.ir import LineCoverage


def _repo(tmp_path: Path, *names: str) -> Path:
    repo = tmp_path / "repo"
    for name in names:
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x = 1\n")
    return repo


def test_parses_sf_da_and_sorts(tmp_path: Path) -> None:
    repo = _repo(tmp_path, "pkg/m.py", "a.py")
    text = "TN:\nSF:pkg/m.py\nDA:2,0\nDA:1,3\nend_of_record\nSF:a.py\nDA:5,1\nend_of_record\n"
    assert parse_lcov(text, repo) == [
        LineCoverage("a.py", 5, 1),
        LineCoverage("pkg/m.py", 1, 3),
        LineCoverage("pkg/m.py", 2, 0),
    ]


def test_sums_duplicate_lines_across_records(tmp_path: Path) -> None:
    repo = _repo(tmp_path, "a.py")
    text = "SF:a.py\nDA:1,1\nDA:1,2\nend_of_record\nSF:a.py\nDA:1,4\nend_of_record\n"
    assert parse_lcov(text, repo) == [LineCoverage("a.py", 1, 7)]


def test_resolves_absolute_and_backslash_paths(tmp_path: Path) -> None:
    repo = _repo(tmp_path, "pkg/m.py", "x/y.py")
    absolute = (repo / "x" / "y.py").resolve()
    text = f"SF:pkg\\m.py\nDA:1,1\nend_of_record\nSF:{absolute}\nDA:2,1\nend_of_record\n"
    assert parse_lcov(text, repo) == [LineCoverage("pkg/m.py", 1, 1), LineCoverage("x/y.py", 2, 1)]


def test_drops_files_outside_root_and_missing_files(tmp_path: Path) -> None:
    repo = _repo(tmp_path, "in.py")
    outside = tmp_path / "outside.py"
    outside.write_bytes(b"x = 1\n")
    text = (
        f"SF:{outside}\nDA:1,1\nend_of_record\n"
        "SF:../outside.py\nDA:1,1\nend_of_record\n"
        "SF:missing.py\nDA:1,1\nend_of_record\n"
        "SF:in.py\nDA:3,2\nend_of_record\n"
    )
    assert parse_lcov(text, repo) == [LineCoverage("in.py", 3, 2)]


def test_ignores_unused_records_and_checksum(tmp_path: Path) -> None:
    repo = _repo(tmp_path, "a.py")
    text = (
        "TN:test\nSF:a.py\nFN:1,f\nFNDA:3,f\nFNF:1\nFNH:1\n"
        "DA:1,2,abcdef==\nBRDA:1,0,0,1\nBRF:1\nBRH:1\nLF:1\nLH:1\nXX:unknown\nend_of_record\n"
    )
    assert parse_lcov(text, repo) == [LineCoverage("a.py", 1, 2)]


def test_reads_crlf_blank_lines_and_missing_end_of_record(tmp_path: Path) -> None:
    repo = _repo(tmp_path, "a.py")
    text = "SF:a.py\r\n\r\nDA:1,1\r\nDA:2,0\r\n"  # end_of_record なしで終わる
    assert parse_lcov(text, repo) == [LineCoverage("a.py", 1, 1), LineCoverage("a.py", 2, 0)]


@pytest.mark.parametrize(
    "text",
    [
        "DA:1,1\nSF:a.py\nend_of_record\n",  # SF より前の DA
        "SF:a.py\nDA:1\nend_of_record\n",  # 項目が足りない
        "SF:a.py\nDA:x,1\nend_of_record\n",  # 行が整数でない
        "SF:a.py\nDA:1,1e+06\nend_of_record\n",  # 指数表記
        "SF:a.py\nDA:1,1.5\nend_of_record\n",  # 小数
        "SF:a.py\nDA:1,-1\nend_of_record\n",  # 負の実行回数
        "SF:a.py\nDA:0,1\nend_of_record\n",  # 行が範囲外
        "SF:a.py\nDA:1_0,1\nend_of_record\n",  # 数字以外の文字
        "end_of_record\nDA:1,1\n",  # end_of_record のあとの DA
    ],
)
def test_malformed_records_raise_e004(tmp_path: Path, text: str) -> None:
    repo = _repo(tmp_path, "a.py")
    with pytest.raises(CoverageError) as error:
        parse_lcov(text, repo)
    assert error.value.code == "E-004"
    assert error.value.exit_code == 3


def test_malformed_da_is_rejected_even_for_dropped_files(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    with pytest.raises(CoverageError):
        parse_lcov("SF:missing.py\nDA:x,1\nend_of_record\n", repo)


def test_load_lcov_reads_utf8_with_bom(tmp_path: Path) -> None:
    repo = _repo(tmp_path, "a.py")
    path = tmp_path / "lcov.info"
    path.write_bytes("\ufeffSF:a.py\nDA:1,1\nend_of_record\n".encode("utf-8"))
    assert load_lcov(path, repo) == [LineCoverage("a.py", 1, 1)]


def test_load_lcov_rejects_unreadable_or_non_utf8(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    broken = tmp_path / "lcov.info"
    broken.write_bytes(b"SF:\xff\xfe\n")
    with pytest.raises(CoverageError):
        load_lcov(broken, repo)
    with pytest.raises(CoverageError):
        load_lcov(tmp_path / "missing.info", repo)

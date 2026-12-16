"""Phase 2 の CLI 結合テスト（LCOV、--html。TR-029、TR-109〜TR-111、TR-114）。"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from ripple_cov import html_report
from ripple_cov.cli import main

C_PY = "def c():\n    return 1\n"
B_PY = "from app.c import c\n\ndef b():\n    return c()\n"
A_PY = "from app.b import b\n\ndef a():\n    return b()\n"
DIFF_C = "diff --git a/app/c.py b/app/c.py\n--- a/app/c.py\n+++ b/app/c.py\n@@ -2 +2 @@\n-    return 0\n+    return 1\n"
# test_cli.py の project と同じ内容を、Cobertura と LCOV の両方で作る
LCOV = "TN:\nSF:app/c.py\nDA:1,1\nDA:2,1\nend_of_record\nSF:app/b.py\nDA:3,1\nDA:4,0\nend_of_record\n"


def _write(root: Path, files: dict[str, str]) -> None:
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode("utf-8"))


def _cobertura(repo: Path) -> Path:
    classes = {"app/c.py": [(1, 1), (2, 1)], "app/b.py": [(3, 1), (4, 0)]}
    body = ""
    for filename, lines in classes.items():
        rows = "".join(f'<line number="{number}" hits="{hits}"/>' for number, hits in lines)
        body += f'<class filename="{filename}" name="x"><methods/><lines>{rows}</lines></class>'
    xml = (
        '<?xml version="1.0" ?><coverage>'
        f"<sources><source>{repo}</source></sources>"
        f"<packages><package name='p'><classes>{body}</classes></package></packages></coverage>"
    )
    path = repo.parent / "coverage.xml"
    path.write_bytes(xml.encode("utf-8"))
    return path


@pytest.fixture
def project(tmp_path: Path) -> dict[str, Path]:
    repo = tmp_path / "repo"
    _write(repo, {"app/c.py": C_PY, "app/b.py": B_PY, "app/a.py": A_PY})
    diff = tmp_path / "change.diff"
    diff.write_bytes(DIFF_C.encode("utf-8"))
    lcov = tmp_path / "lcov.info"
    lcov.write_bytes(LCOV.encode("utf-8"))
    return {"repo": repo, "diff": diff, "xml": _cobertura(repo), "lcov": lcov, "out": tmp_path / "impact.html"}


def _run(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, str, str]:
    code = main(list(args))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def _args(project: dict[str, Path], coverage: str = "xml", *extra: str) -> list[str]:
    return ["--repo", str(project["repo"]), "--diff-file", str(project["diff"]), "--coverage", str(project[coverage]), *extra]


# --- LCOV（TR-109） ----------------------------------------------------------


def test_lcov_gives_the_same_output_as_cobertura(project: dict[str, Path], capsys: pytest.CaptureFixture[str]) -> None:
    from_xml = _run(capsys, *_args(project, "xml"))
    from_lcov = _run(capsys, *_args(project, "lcov"))
    assert from_xml[0] == 0
    assert from_xml == from_lcov
    assert "app/b.py::b" in from_lcov[1]


def test_format_is_detected_by_content_not_extension(
    project: dict[str, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    renamed = tmp_path / "report.xml"
    renamed.write_bytes(project["lcov"].read_bytes())
    project["renamed"] = renamed
    assert _run(capsys, *_args(project, "renamed")) == _run(capsys, *_args(project, "xml"))


@pytest.mark.parametrize("content", [b"", b"just text\n", b"TN:\nDA:1,1\n"])
def test_undetectable_coverage_is_e004(
    project: dict[str, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str], content: bytes
) -> None:
    bad = tmp_path / "bad.info"
    bad.write_bytes(content)
    project["bad"] = bad
    code, out, err = _run(capsys, *_args(project, "bad"))
    assert code == 3
    assert out == ""
    assert err.startswith("ERROR [E-004]:")


def test_malformed_lcov_is_e004(project: dict[str, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    bad = tmp_path / "bad.info"
    bad.write_bytes(b"SF:app/c.py\nDA:1,1e+06\nend_of_record\n")
    project["bad"] = bad
    code, out, err = _run(capsys, *_args(project, "bad"))
    assert (code, out) == (3, "")
    assert err.startswith("ERROR [E-004]:")


# --- --html（TR-029、TR-111、TR-112） ----------------------------------------


def test_html_option_writes_file_and_adds_one_line(project: dict[str, Path], capsys: pytest.CaptureFixture[str]) -> None:
    plain = _run(capsys, *_args(project))
    code, out, err = _run(capsys, *_args(project, "xml", "--html", str(project["out"])))
    assert code == 0
    assert err == ""
    lines = out.splitlines()
    assert lines[1] == f"# HTML: {project['out']}"  # `# 条件:` の次
    assert "\n".join(lines[:1] + lines[2:]) + "\n" == plain[1]
    assert "# HTML:" not in plain[1]
    document = project["out"].read_bytes().decode("utf-8")
    assert document.startswith("<!DOCTYPE html>\n")
    assert "<svg" in document
    assert "app/c.py::c" in document
    assert b"\r" not in project["out"].read_bytes()


def test_html_file_is_overwritten_and_deterministic(project: dict[str, Path], capsys: pytest.CaptureFixture[str]) -> None:
    project["out"].write_bytes(b"old content")
    _run(capsys, *_args(project, "xml", "--html", str(project["out"])))
    first = project["out"].read_bytes()
    _run(capsys, *_args(project, "xml", "--html", str(project["out"])))
    assert project["out"].read_bytes() == first
    assert b"old content" not in first


def test_html_matches_between_cobertura_and_lcov(project: dict[str, Path], capsys: pytest.CaptureFixture[str]) -> None:
    other = project["out"].with_name("other.html")
    _run(capsys, *_args(project, "xml", "--html", str(project["out"])))
    _run(capsys, *_args(project, "lcov", "--html", str(other)))
    assert project["out"].read_bytes() == other.read_bytes()


def test_html_for_empty_result(project: dict[str, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    diff = tmp_path / "readme.diff"
    diff.write_bytes(b"--- a/README.md\n+++ b/README.md\n@@ -1 +1 @@\n")
    project["diff"] = diff
    code, out, _ = _run(capsys, *_args(project, "xml", "--html", str(project["out"])))
    assert code == 0
    assert "# 結果: 該当なし（Seed がありません）" in out
    document = project["out"].read_text(encoding="utf-8")
    assert "該当なし（Seed がありません）" in document
    assert "<svg" not in document


def test_html_shows_distinctions_from_text_output(project: dict[str, Path], capsys: pytest.CaptureFixture[str]) -> None:
    _, out, _ = _run(capsys, *_args(project, "xml", "--html", str(project["out"])))
    document = project["out"].read_text(encoding="utf-8")
    unknown_ids = [line.split("\t")[6] for line in out.splitlines() if "\t" in line and line.split("\t")[3] == "不明"]
    assert unknown_ids == ["app/a.py::a"]
    # Cov 不明のノードに unknown クラス、表の行にも unknown クラスが付く
    assert len(re.findall(r'<g class="node [^"]*\bunknown\b', document)) == 1
    assert len(re.findall(r'<tr class="unknown">', document)) == 1


# --- --html の異常（TR-110） -------------------------------------------------


def test_html_to_existing_directory_is_e001(project: dict[str, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, err = _run(capsys, *_args(project, "xml", "--html", str(tmp_path)))
    assert (code, out) == (2, "")
    assert err.startswith("ERROR [E-001]:")


def test_html_to_missing_parent_is_e001(project: dict[str, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    target = tmp_path / "no_such_dir" / "impact.html"
    code, out, err = _run(capsys, *_args(project, "xml", "--html", str(target)))
    assert (code, out) == (2, "")
    assert err.startswith("ERROR [E-001]:")
    assert not target.parent.exists()


@pytest.mark.parametrize("key", ["xml", "diff"])
def test_html_same_as_input_file_is_e001_and_input_is_kept(
    project: dict[str, Path], capsys: pytest.CaptureFixture[str], key: str
) -> None:
    before = project[key].read_bytes()
    code, out, err = _run(capsys, *_args(project, "xml", "--html", str(project[key])))
    assert (code, out) == (2, "")
    assert err.startswith("ERROR [E-001]:")
    assert project[key].read_bytes() == before


def test_html_write_failure_is_e008_with_exit_4_and_no_stdout(
    project: dict[str, Path], capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    project["out"].write_bytes(b"old")

    def fail(_src: object, _dst: object) -> None:
        raise PermissionError("denied")

    monkeypatch.setattr(html_report.os, "replace", fail)
    code, out, err = _run(capsys, *_args(project, "xml", "--html", str(project["out"])))
    assert code == 4
    assert out == ""
    assert err.startswith("ERROR [E-008]:")
    assert project["out"].read_bytes() == b"old"
    assert [path.name for path in project["out"].parent.iterdir() if path.name.endswith(".tmp")] == []


def test_html_not_written_when_input_fails(project: dict[str, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    bad = tmp_path / "bad.info"
    bad.write_bytes(b"")
    project["bad"] = bad
    code, _, _ = _run(capsys, *_args(project, "bad", "--html", str(project["out"])))
    assert code == 3
    assert not project["out"].exists()


def test_help_mentions_html_and_lcov(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = _run(capsys, "--help")
    assert code == 0
    assert "--html" in out
    assert "LCOV" in out

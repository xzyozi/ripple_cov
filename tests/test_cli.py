"""CLI の結合テスト（TR-015、TR-016、TR-101〜TR-108）。"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from ripple_cov.cli import main

C_PY = "def c():\n    return 1\n"
B_PY = "from app.c import c\n\ndef b():\n    return c()\n"
A_PY = "from app.b import b\n\ndef a():\n    return b()\n"
DIFF_C = "diff --git a/app/c.py b/app/c.py\n--- a/app/c.py\n+++ b/app/c.py\n@@ -2 +2 @@\n-    return 0\n+    return 1\n"


def _write(root: Path, files: dict[str, str]) -> None:
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode("utf-8"))


def _coverage(repo: Path, classes: dict[str, list[tuple[int, int]]], name: str = "coverage.xml") -> Path:
    body = ""
    for filename, lines in classes.items():
        rows = "".join(f'<line number="{number}" hits="{hits}"/>' for number, hits in lines)
        body += f'<class filename="{filename}" name="x"><methods/><lines>{rows}</lines></class>'
    xml = (
        '<?xml version="1.0" ?><coverage>'
        f"<sources><source>{repo}</source></sources>"
        f"<packages><package name='p'><classes>{body}</classes></package></packages></coverage>"
    )
    path = repo.parent / name
    path.write_bytes(xml.encode("utf-8"))
    return path


@pytest.fixture
def project(tmp_path: Path) -> tuple[Path, Path, Path]:
    """（リポジトリ、差分ファイル、カバレッジ）。c を変更し、b は半分、a は不明、c は全部カバー。"""
    repo = tmp_path / "repo"
    _write(repo, {"app/c.py": C_PY, "app/b.py": B_PY, "app/a.py": A_PY})
    diff = tmp_path / "change.diff"
    diff.write_bytes(DIFF_C.encode("utf-8"))
    cov = _coverage(repo, {"app/c.py": [(1, 1), (2, 1)], "app/b.py": [(3, 1), (4, 0)]})
    return repo, diff, cov


def _run(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, str, str]:
    code = main(list(args))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def _base_args(project: tuple[Path, Path, Path]) -> list[str]:
    repo, diff, cov = project
    return ["--repo", str(repo), "--diff-file", str(diff), "--coverage", str(cov)]


def test_output_format_and_order(project: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]) -> None:
    code, out, err = _run(capsys, *_base_args(project))
    assert code == 0
    assert err == ""
    assert out.splitlines() == [
        f"# 条件: diff_file={project[1]} edges=all max_depth=5 top=10 exclude_unknown=false",
        "# Seed: 1 件",
        "# 到達: 3 件 / カバレッジ不明: 1 件",
        "1\t0.3962\t1\t0.500\t1\tdirect\tapp/b.py::b\t3-4",
        "  経路: app/b.py::b → app/c.py::c",
        "2\t0.3333\t2\t不明\t0\tdirect\tapp/a.py::a\t3-4",
        "  経路: app/a.py::a → app/b.py::b → app/c.py::c",
        "3\t0.0000\t0\t1.000\t1\tdirect\tapp/c.py::c\t1-2",
        "  経路: app/c.py::c",
    ]


def test_output_is_deterministic(project: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]) -> None:
    first = _run(capsys, *_base_args(project))
    second = _run(capsys, *_base_args(project))
    assert first == second


def test_top_and_exclude_unknown(project: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]) -> None:
    _, out, _ = _run(capsys, *_base_args(project), "--top", "1")
    assert [line.split("\t")[6] for line in out.splitlines() if "\t" in line] == ["app/b.py::b"]

    _, out, _ = _run(capsys, *_base_args(project), "--exclude-unknown")
    ids = [line.split("\t")[6] for line in out.splitlines() if "\t" in line]
    assert ids == ["app/b.py::b", "app/c.py::c"]
    assert "exclude_unknown=true" in out
    assert "# 到達: 3 件 / カバレッジ不明: 1 件" in out  # 外す前の数


def test_truncation_notice(project: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = _run(capsys, *_base_args(project), "--max-depth", "1")
    assert code == 0
    assert "# 注意: 探索を max_depth で打ち切りました（先に呼び出し元が残っています）" in out
    assert "# 到達: 2 件" in out
    assert "app/a.py::a" not in out


def test_heuristic_notice_and_edges_direct(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo = tmp_path / "repo"
    _write(repo, {"m/k.py": "class K:\n    def run(self):\n        return 1\n", "m/user.py": "def use(obj):\n    return obj.run()\n"})
    diff = tmp_path / "d.diff"
    diff.write_bytes(b"--- a/m/k.py\n+++ b/m/k.py\n@@ -3 +3 @@\n")
    cov = _coverage(repo, {"m/k.py": [(2, 1), (3, 1)], "m/user.py": [(1, 1), (2, 0)]})
    args = ["--repo", str(repo), "--diff-file", str(diff), "--coverage", str(cov)]

    _, out, _ = _run(capsys, *args)
    assert "# 注意: heuristic の経路を含みます" in out
    use_line = next(line for line in out.splitlines() if "m/user.py::use" in line and "\t" in line)
    assert use_line.split("\t")[5] == "heuristic"

    _, out, _ = _run(capsys, *args, "--edges", "direct")
    assert "# 注意: heuristic" not in out
    assert "\theuristic\t" not in out
    assert "m/user.py::use" not in out


def test_no_seed_is_not_an_error(project: tuple[Path, Path, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo, _, cov = project
    diff = tmp_path / "readme.diff"
    diff.write_bytes(b"--- a/README.md\n+++ b/README.md\n@@ -1 +1 @@\n")
    code, out, _ = _run(capsys, "--repo", str(repo), "--diff-file", str(diff), "--coverage", str(cov))
    assert code == 0
    assert "# Seed: 0 件" in out
    assert "# 結果: 該当なし（Seed がありません）" in out


def test_all_filtered_out_reports_no_matching_function(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _write(repo, {"app/c.py": C_PY})
    diff = tmp_path / "d.diff"
    diff.write_bytes(DIFF_C.encode("utf-8"))
    cov = _coverage(repo, {})
    code, out, _ = _run(capsys, "--repo", str(repo), "--diff-file", str(diff), "--coverage", str(cov), "--exclude-unknown")
    assert code == 0
    assert "# 結果: 該当なし（条件に合う関数がありません）" in out


def test_syntax_error_file_warns_on_stderr_and_continues(
    project: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    repo = project[0]
    _write(repo, {"broken.py": "def x(:\n"})
    code, out, err = _run(capsys, *_base_args(project))
    assert code == 0
    assert err.startswith("WARN [E-005]: broken.py:")
    assert "# 注意: 解析できずにスキップしたファイル: 1 件" in out
    assert "app/b.py::b" in out
    assert "WARN" not in out


def test_stdout_and_stderr_never_contain_source_code(
    project: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    repo = project[0]
    _write(repo, {"broken.py": "def secret_name(:\n    password = 'hunter2'\n"})
    _, out, err = _run(capsys, *_base_args(project))
    for text in (out, err):
        assert "hunter2" not in text
        assert "return c()" not in text


@pytest.mark.parametrize(
    "extra",
    [
        ["--top", "0"],
        ["--top", "x"],
        ["--max-depth", "0"],
        ["--edges", "some"],
        ["--base", "HEAD"],  # --diff-file と同時指定
        ["--base=-x", "--no-such-option"],
    ],
)
def test_usage_errors_exit_2(
    project: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str], extra: list[str]
) -> None:
    code, out, err = _run(capsys, *_base_args(project), *extra)
    assert code == 2
    assert out == ""
    assert err.startswith("ERROR [E-001]:")


def test_missing_coverage_argument_exits_2(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, err = _run(capsys, "--base", "HEAD")
    assert (code, out) == (2, "")
    assert err.startswith("ERROR [E-001]:")


def test_option_like_base_is_rejected(project: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]) -> None:
    repo, _, cov = project
    code, _, err = _run(capsys, "--repo", str(repo), "--coverage", str(cov), "--base=--output=x")
    assert code == 2
    assert err.startswith("ERROR [E-001]:")


def test_repo_must_be_a_directory(project: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]) -> None:
    _, diff, cov = project
    code, _, err = _run(capsys, "--repo", str(diff), "--diff-file", str(diff), "--coverage", str(cov))
    assert code == 2
    assert err.startswith("ERROR [E-001]:")


def test_input_failures_exit_3_without_output(project: tuple[Path, Path, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo, diff, cov = project
    cases = [
        (["--repo", str(repo), "--diff-file", str(tmp_path / "none.diff"), "--coverage", str(cov)], "E-003"),
        (["--repo", str(repo), "--diff-file", str(diff), "--coverage", str(tmp_path / "none.xml")], "E-004"),
    ]
    broken = tmp_path / "broken.xml"
    broken.write_bytes(b"<coverage>")
    cases.append((["--repo", str(repo), "--diff-file", str(diff), "--coverage", str(broken)], "E-004"))
    for args, error_code in cases:
        code, out, err = _run(capsys, *args)
        assert code == 3
        assert out == ""
        assert err.startswith(f"ERROR [{error_code}]:")


def test_help_exits_0_on_stdout(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, err = _run(capsys, "--help")
    assert code == 0
    assert "--coverage" in out
    assert err == ""


# --- git を使う結合テスト ----------------------------------------------------


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "core.autocrlf=false", *args],
        check=True,
        capture_output=True,
    )


@pytest.mark.skipif(shutil.which("git") is None, reason="git が必要")
def test_git_working_tree_diff_end_to_end(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo = tmp_path / "repo"
    _write(repo, {"app/c.py": "def c():\n    return 0\n", "app/b.py": B_PY, "app/a.py": A_PY})
    _git(tmp_path, "init", "-b", "main", str(repo))
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")
    _write(repo, {"app/c.py": C_PY})  # c の 2 行目を変更
    cov = _coverage(repo, {"app/b.py": [(3, 1), (4, 0)]})

    code, out, err = _run(capsys, "--repo", str(repo), "--coverage", str(cov))
    assert code == 0, err
    assert "# 条件: base=HEAD edges=all" in out
    assert "# Seed: 1 件" in out
    assert [line.split("\t")[6] for line in out.splitlines() if "\t" in line] == [
        "app/c.py::c",
        "app/b.py::b",
        "app/a.py::a",
    ]


@pytest.mark.skipif(shutil.which("git") is None, reason="git が必要")
def test_unknown_revision_exits_3(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo = tmp_path / "repo"
    _write(repo, {"app/c.py": C_PY})
    _git(tmp_path, "init", "-b", "main", str(repo))
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")
    cov = _coverage(repo, {})
    code, out, err = _run(capsys, "--repo", str(repo), "--coverage", str(cov), "--base", "no-such-rev")
    assert code == 3
    assert out == ""
    assert err.startswith("ERROR [E-002]:")

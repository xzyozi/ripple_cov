"""C-001 Git差分アダプタのテスト（TR-001、TR-002）。"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from ripple_cov.adapters import git_diff
from ripple_cov.adapters.git_diff import fetch_diff, parse_diff, read_diff_file, validate_base
from ripple_cov.errors import GitError, InputReadError, UsageError
from ripple_cov.ir import ChangeRange


def _diff(path: str, *hunks: str) -> str:
    header = f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n"
    return header + "".join(f"{hunk}\n-x\n+y\n" for hunk in hunks)


def test_single_line_change_omits_count() -> None:
    assert parse_diff(_diff("pkg/m.py", "@@ -5 +5 @@")) == [ChangeRange("pkg/m.py", 5, 5)]


def test_multi_line_change_uses_new_side() -> None:
    assert parse_diff(_diff("m.py", "@@ -3,2 +3,4 @@")) == [ChangeRange("m.py", 3, 6)]


def test_multiple_hunks_in_one_file() -> None:
    text = _diff("m.py", "@@ -1 +1 @@", "@@ -10,0 +11,2 @@")
    assert parse_diff(text) == [ChangeRange("m.py", 1, 1), ChangeRange("m.py", 11, 12)]


def test_deletion_only_spans_surrounding_lines() -> None:
    # 変更後の行数が0: 直前の行 c から c+1 まで
    assert parse_diff(_diff("m.py", "@@ -5,2 +4,0 @@")) == [ChangeRange("m.py", 4, 5)]


def test_deletion_at_top_of_file_is_clamped_to_first_line() -> None:
    assert parse_diff(_diff("m.py", "@@ -1,2 +0,0 @@")) == [ChangeRange("m.py", 1, 1)]


def test_new_file_covers_all_lines() -> None:
    text = "diff --git a/n.py b/n.py\nnew file mode 100644\n--- /dev/null\n+++ b/n.py\n@@ -0,0 +1,3 @@\n+a\n+b\n+c\n"
    assert parse_diff(text) == [ChangeRange("n.py", 1, 3)]


def test_deleted_file_is_ignored() -> None:
    text = "diff --git a/d.py b/d.py\ndeleted file mode 100644\n--- a/d.py\n+++ /dev/null\n@@ -1,2 +0,0 @@\n-a\n-b\n"
    assert parse_diff(text) == []


def test_binary_and_empty_diff_yield_nothing() -> None:
    assert parse_diff("") == []
    assert parse_diff("diff --git a/x.bin b/x.bin\nBinary files a/x.bin and b/x.bin differ\n") == []


def test_path_with_trailing_tab_and_quotes() -> None:
    text = '--- a/a b.py\t\n+++ b/a b.py\t\n@@ -1 +1 @@\n--- "a/q.py"\n+++ "b/q.py"\n@@ -2 +2 @@\n'
    assert parse_diff(text) == [ChangeRange("a b.py", 1, 1), ChangeRange("q.py", 2, 2)]


def test_validate_base_rejects_option_like_values() -> None:
    with pytest.raises(UsageError):
        validate_base("--output=x")
    with pytest.raises(UsageError):
        validate_base("")
    validate_base("HEAD~1")


def test_fetch_diff_rejects_option_like_base_without_running_git(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args: object, **kwargs: object) -> None:
        raise AssertionError("git を実行してはいけない")

    monkeypatch.setattr(subprocess, "run", fail)
    with pytest.raises(UsageError):
        fetch_diff(Path("."), "-x")


def test_fetch_diff_maps_missing_git_and_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(*args: object, **kwargs: object) -> None:
        raise FileNotFoundError

    monkeypatch.setattr(git_diff.subprocess, "run", missing)
    with pytest.raises(GitError):
        fetch_diff(Path("."), "HEAD")

    def slow(*args: object, **kwargs: object) -> None:
        raise subprocess.TimeoutExpired(cmd="git", timeout=1)

    monkeypatch.setattr(git_diff.subprocess, "run", slow)
    with pytest.raises(GitError):
        fetch_diff(Path("."), "HEAD")


def test_fetch_diff_fails_outside_repository(tmp_path: Path) -> None:
    with pytest.raises(GitError):
        fetch_diff(tmp_path, "HEAD")


def test_read_diff_file_missing(tmp_path: Path) -> None:
    with pytest.raises(InputReadError):
        read_diff_file(tmp_path / "none.diff")

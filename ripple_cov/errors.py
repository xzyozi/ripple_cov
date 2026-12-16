"""エラーの分類（RIP-DD-001 の 4.1、RIP-IF-001 の 4.1.3）。"""

from __future__ import annotations

EXIT_UNEXPECTED = 1
EXIT_USAGE = 2
EXIT_INPUT = 3
EXIT_OUTPUT = 4


class RippleError(Exception):
    """回復できないエラー。CLI が終了コードへ対応付ける。"""

    code = "E-007"
    exit_code = EXIT_UNEXPECTED

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class UsageError(RippleError):
    code = "E-001"
    exit_code = EXIT_USAGE


class GitError(RippleError):
    code = "E-002"
    exit_code = EXIT_INPUT


class InputReadError(RippleError):
    code = "E-003"
    exit_code = EXIT_INPUT


class CoverageError(RippleError):
    code = "E-004"
    exit_code = EXIT_INPUT


class OutputError(RippleError):
    """出力ファイル（--html）を書けない（E-008）。"""

    code = "E-008"
    exit_code = EXIT_OUTPUT

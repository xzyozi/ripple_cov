#!/usr/bin/env bash
# プロジェクト固有の CI 契約（.github/workflows/ci.yml から実行される）。
# ソースコードを追加したため、README の「CI契約」に従って追加した。
# 品質ゲート（ruff、mypy、pytest）は ci-python.yml と同じ内容を実行する。
set -euo pipefail

python3 -m venv .venv
# shellcheck disable=SC1091
source .venv/bin/activate
python -m pip install --quiet --upgrade pip
python -m pip install --quiet -e ".[dev]"

ruff check .
ruff format --check .
mypy .
pytest

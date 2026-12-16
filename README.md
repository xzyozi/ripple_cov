# ripple_cov

変更行ではなく、変更の波及先にあるテスト不足を見つけるローカル完結型アナライザです。

Git差分、静的コールグラフ、カバレッジレポートを共通の中間表現上で突き合わせ、今回の修正で壊れる可能性が高く、かつテストが抜けている関数を特定します。

状態: Phase 1（Python の `ast` と Cobertura XML による縦断実装）と Phase 2（LCOV の読み込み、影響サブグラフの単一 HTML 出力）を実装済み。要求は GitHub Issue #3、設計は `docs/design/` の `RIP-BD-001`（基本設計）、`RIP-DD-001`（詳細設計）、`RIP-IF-001`（CLI仕様）を参照してください。

## 使い方

テストランナーで Cobertura XML または LCOV を作成してから実行します。形式は拡張子ではなく中身で自動判定します。Python 3.10 以上が必要で、実行時の依存パッケージはありません。

```powershell
# 作業ツリーの変更（HEAD との差分）の波及先を、リスクの高い順に 10 件表示する
python -m ripple_cov --coverage coverage.xml

# main との差分で、direct の辺だけを使い、カバレッジ情報が無い関数を除く
python -m ripple_cov --coverage coverage.xml --base main --edges direct --exclude-unknown

# LCOV を使い、影響パスの図と順位表を単一の HTML に書き出す（ネットワーク接続なしで開ける）
python -m ripple_cov --coverage lcov.info --html impact.html
```

出力は「確認すべき候補」で、品質の保証や合否判定ではありません。引数、出力の形式、終了コードは `docs/design/RIP-IF-001_CLI仕様書.md` を参照してください。

実ツール（lcov、gcov、coverage.py）が出力した LCOV での確認と、ブラウザでの HTML の表示・操作の確認は、まだ行っていません（手書きのサンプルによるテストのみ）。

## 構成

- `ripple_cov/`: 実装。`adapters/`（入力アダプタ）、`core/`（コア。アダプタに依存しない）、`report.py`・`html_report.py`・`cli.py`（出力）
- `tests/`: テスト
- `pyproject.toml`: Pythonプロジェクトと開発ツールの基本設定
- `docs/`: 要求、設計、手順、検証結果などのドキュメント
- `.github/workflows/`: Python、ドキュメント、Mermaid図のCI定義
- `.github/scripts/`: CIから呼び出す検証スクリプト
- `.github/ci.sh`: プロジェクト固有の CI 契約（ruff、mypy、pytest）

初期構成は DEFAULT_PROJECT の `main`（`f0689fc`）から、Pythonプロジェクトに必要なものだけを一度コピーして取り込みました。TypeScript用とミューテーションテスト用の設定は取り込んでいません。

## ドキュメント検証

ローカルでは次のコマンドで、`docs/` とルートREADMEを検証できます。

```powershell
python .github/scripts/validate_docs.py docs README.md
```

Mermaid図を検証する場合は、Node.jsが必要です。

```powershell
node .github/scripts/validateMermaidMarkdown.mjs --all
```

## CI契約

プロジェクト固有のビルド・テストは、`.github/ci.sh` または `Makefile` の `ci` ターゲットから実行します。ラッパースクリプトは `set -euo pipefail` を使用し、Makefileでは検証コマンドの失敗を無視しません。

契約が存在しない場合の扱いは、`.github/workflows/ci.yml` がソースコードの有無で動的に決めます。

| 状態                                 | 結果                   |
| :----------------------------------- | :--------------------- |
| 契約あり                             | 契約を実行する         |
| 契約なし・ソースコードあり           | 設定漏れとして失敗する |
| 契約なし・ソースコードなし（現時点） | 警告のみで成功する     |

ソースコードの判定では、`.github/`、`docs/`、`templates/`、`tests/` を除きます。最初のソースコードを追加する時は、同時に `.github/ci.sh` を追加してください。リポジトリ変数 `CI_REQUIRE_CONTRACT` を `true` にすると契約なしを常に失敗にし、`false` にすると常に警告のみにします。

文書検証の対象は `docs/**/*.md` とルート `README.md` です。文書検証のスクリプトまたはワークフローが変更された場合も起動します。Mermaid検証は同じ文書範囲を対象にし、検証スクリプトと関連ワークフローの変更でも起動します。

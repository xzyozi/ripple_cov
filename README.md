# ripple_cov

変更行ではなく、変更の波及先にあるテスト不足を見つけるローカル完結型アナライザです。

Git差分、静的コールグラフ、カバレッジレポートを共通の中間表現上で突き合わせ、今回の修正で壊れる可能性が高く、かつテストが抜けている関数を特定します。

状態: 初期登録（実装前）。

## 構成

- `pyproject.toml`: Pythonプロジェクトと開発ツールの基本設定
- `docs/`: 要求、設計、手順、検証結果などのドキュメント
- `.github/workflows/`: Python、ドキュメント、Mermaid図のCI定義
- `.github/scripts/`: CIから呼び出す検証スクリプト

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

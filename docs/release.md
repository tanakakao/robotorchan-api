# v0.1.0 リリース候補の判定手順

候補の Python 配布版は `0.1.0rc1`、候補タグ名は `v0.1.0-rc.1`。本書は手順を記録する。タグ作成、マージ、外部公開にはそれぞれ承認が必要。プロジェクトのライセンスと再配布条件を権利者に確認するまで外部配布を保留する。

## 1. ソースと契約

1. レビュー対象のコミットを記録し、作業ツリーがクリーンで、pyproject.toml と変更履歴の版が一致することを確認する。
2. [運用手順](operations.md) に従ってロックからビルドする。wheel はソースと別の仮想環境に導入する。インストール済みの版を使って `python scripts/openapi_snapshot.py` を実行する。生成物は [OpenAPI 3.1](openapi.json) と比較され、差分があれば終了コード1になる。
3. 意図した変更の場合だけ、入力必須化、列挙値、型、認証、ステータスコードへの影響を確認する。HTTP 契約とクライアントを更新してから `python scripts/openapi_snapshot.py --write` を実行し、Git 差分をレビューする。破壊的な変更を既存の v1 に混ぜない。
4. Phase 14 のインストール済み wheel から取得したスキーマを比較した結果、差分は info.version のみ。45パス、53操作、97コンポーネントスキーマ。動的な計算部品の設定スキーマは別に検証する。

## 2. 検証

- 基本環境で `python -m ruff check .`、`python -m ruff format --check .`、`python -m pytest`。クリーン環境で `python -m pip check` と CLI の起動確認を行う。
- [実行ガイド](guide.md) の固定版 CPU 環境で `python scripts/audit_stage0.py`、`python -m pytest`、`python scripts/run_notebooks.py`。信頼できる章のサンプル出力を更新する場合だけ --record を使い、認証情報、個人データ、パスが含まれないことを確認する。
- [性能測定](performance.md) の条件で目標を再確認する。今回の予測時間と追加 RSS は暫定目標を超えている。運用先の負荷条件に対する受容可否を公開判断に含める。
- [CI](https://github.com/tanakakao/robotorchan-api/actions/workflows/ci.yml) の対象 SHA で Ubuntu・Windows × Python 3.11〜3.13 の wheel 6件、両 OS の Python 3.12 CPU 本体2件、Ubuntu の独立拡張1件を確認する。本体で第1〜6・8章、拡張で第7章を実行する。Windows での独立拡張や GPU 利用は検証対象外。
- 更新前のオフラインバックアップ、新しい保存先への復元、再起動後の予測と履歴取得を確認する。旧スキーマを直接上書きする前に復元可能な原本を確保する。

## 3. 承認後の作業

レビュー済みの main で CI を再確認する。対象 SHA と未使用の候補タグ名を照合し、承認された SHA を指す注釈付きタグを作成する。候補の wheel をそのソースから再ビルドして検証し、`python -m pip hash dist/robotorchan_api-0.1.0rc1-py3-none-any.whl` でハッシュを記録する。ソース SHA、ハッシュ、ロック、復旧手順、既知の制限、CI URL をリリースノートに含める。承認された配布先に限りタグと候補成果物を公開する。

正式版は別途配布版を 0.1.0 に更新し、OpenAPI、変更履歴、インストール例を合わせて同じ検証を繰り返す。公開後に問題が判明した場合は以後の配布を停止し、既存タグを書き換えず、新しい修正版で対応する。保存データの復旧は[運用手順](operations.md)に従う。

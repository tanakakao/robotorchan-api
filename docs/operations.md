# ローカル導入・更新・復旧

## wheel の検証

リポジトリ直下で README の手順に従い、ビルド用の新しい仮想環境を有効化する。次のコマンドは Bash と PowerShell で共通。

```sh
python -m pip install --require-hashes -r requirements-wheel.lock
python -m build --wheel --no-isolation
python -m venv .venv-runtime
```

ビルド環境を deactivate し、Linux では `source .venv-runtime/bin/activate`、Windows では `.\.venv-runtime\Scripts\Activate.ps1` で別環境を有効化する。

```sh
python -m pip install --require-hashes -r requirements-runtime.lock
python -m pip install --no-deps dist/robotorchan_api-0.1.0.dev14-py3-none-any.whl
python -m pip check
robotorchan-api serve --data-dir ./workspace
```

起動後、GET /readyz と認証付き GET /api/v1/info でサービスと版を確認する。ロックは基本サービスと HTTP クライアント用、およびそれらにビルド・試験用ツールを加えたもの。uv 0.13.9 で各ファイル冒頭のコマンドから生成した。更新時は両方を再生成し、変更した版とハッシュをレビューし、CI で両 OS の wheel を確認する。ローカルで作った wheel 自体の署名は含まない。

数値計算を使う場合は README の Phase 03、12 の手順で必要な依存を加え、再度 pip check を行う。本体と拡張の Git SHA、CPU 版 torch と BoTorch の指定は別管理。数値ライブラリの全推移依存のハッシュ固定は対象外。同じ依存を再現できるよう、更新前の wheel、ロック、Python と OS の版、`python -m pip list --format=freeze` の結果を保管する。

## 停止・保存

1. 新規投入を止め、ジョブとワークフローの完了を確認する。必要なら取消後に終端状態を待つ。CLI を Ctrl+C で終了する。旧版のプロセスも停止し、同一ローカルディスクのデータを別アプリから編集しない。
2. 保存先の親を用意し、十分な空き容量と本人限定のアクセス権を確認する。既存ディレクトリや原本の配下は指定できない。
3. `robotorchan-api backup --data-dir ./workspace --destination ./snapshot-01` を実行する。終了コード0を確認する。失敗時はディスク、権限、稼働プロセス、ジョブ状態を確認する。破損を示す場合は原本を保全して直前の正常な保存分を使用する。途中のコピーや .incomplete を取り除いたコピーを使わない。
4. 保存先には SQLite と参照された CSV が入る。トークンや任意の追加ファイルは含めない。モデル、観測履歴、個人データも含み得るため保管先の暗号化と世代管理は OS 側で行う。

## 更新と復旧確認

- 更新前に現行版で保存する。backup がない旧版から移行する場合は、全プロセス停止後に信頼できるデータディレクトリ全体を OS のバックアップ機能で退避し、別の作業コピーを用意する。DB だけを移動しない。
- 現行スキーマの保存分なら `robotorchan-api backup --data-dir ./snapshot-01 --destination ./restored-01` で作業コピーを作る。バックアップ・原本には直接サーバーを向けない。
- `robotorchan-api serve --data-dir ./restored-01` で起動する。起動時に対応する旧スキーマを v9 へ移行する。移行と backup は別処理で、backup は v9 専用。未知のスキーマや履歴欠損では起動を中止する。移行後のデータを古い実行環境で開かない。
- 新しいトークンでプロジェクト、CSV の版とチェックサム、代表モデルの版指定予測、ワークフローの結果を保存前と比較する。待機ジョブは再投入せず、実行中断分は状態を見て新しいキーで必要な分だけ再実行する。
- 失敗時は停止し、以前の環境と未変更の保存分から別のコピーを作って戻す。複数世代の DB と CSV を混ぜない。第三者から入手したデータディレクトリは開かない。

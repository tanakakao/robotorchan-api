# Phase 05 実装状況

Phase 01 の記録。[完了基準](phase-completion-criteria.md) の Phase 01 を達成（1/15）。[PR #1](https://github.com/tanakakao/robotorchan-api/pull/1) の実装 5d8b5e1 は [CI](https://github.com/tanakakao/robotorchan-api/actions/runs/51975522886) で Ubuntu・Windows × Python 3.11～3.13 の 6/6 が成功。数値ライブラリはこの行列に含まない。API の main は 6f84a5b、開始時の PR と Actions 実行履歴は空。

## Stage 0 監査

[固定版](architecture.md) の scripts/audit_stage0.py による configuration_coverage の集計。各行の unverified、import_unavailable、configuration_only は 0。

| kind | 識別子 | direct | alias_only | base_class_only |
|---|---:|---:|---:|---:|
| model |395|279|114|2|
| acquisition |124|114|10|0|
| optimizer |36|36|0|0|
| search_strategy |14|14|0|0|
| model_proposal |2|2|0|0|
| 合計 |571|445|124|2|

Phase 01 時点で HTTP カタログ 0/571、上記 direct の schema 公開 0/445。native では 1/445 の構築を検証。HTTP 数値実行・永続化・数値 workflow は未提供で、対象操作・保存型・ケースの分母は未確定。health の E2E は 1/1。

## 実行証拠

Debian 13、Python 3.12.14。README の Ruff 2 コマンド、pytest 5/5（test_openapi_and_host_policy、test_invalid_bind 3例、test_cli_health）、wheel ビルド、新規 venv で wheel と dev extra をインストール後の pip check と pytest 5/5 が成功。別環境で上流の固定コミットからビルドし、pip check と監査スクリプトも成功。

開発計画 §14 の上流 Git 以外の公式サイト7件は接続時 403。公式資料の版別照合は保留。この時点での数値機能の範囲は Phase 02 でも同じ。

## Phase 02

main 50ce13a から開始。CLI、Settings、lifespan、SQLite v1、readyz、認証付き info、エラーと要求 ID、ローカル Swagger UI を実装。Linux Python 3.12 で Ruff と pytest 7/7 成功。Chromium で Swagger UI から readyz を実行し 200 を確認。CI は PR の最新結果を参照。worker と数値 adapter は未導入。

## Phase 03

main 7941507 から開始。上流 main は ADR 001 と同じ 10cd0a796b4585e8de81405e16e70f77b3d5be48。Discovery 5種類の 571/571（direct 445、別名124、基底クラス2）と設定専用33種類の80件を合わせ、一覧・詳細は651件。設定定義の対象は445 + 80 = 525件。別名は重複計上しない。数値実行は未提供で全件 runtime_verified=false。永続化・workflow の対象は未確定。

Linux Python 3.12 で基本環境の pytest 8/8。実 CLI の認証付き HTTP で model 395件を取得し、binary.alebo の schema が ALEBOBinarySingleTaskGPClassifier を示すことを確認。全件検証は tests/test_catalog.py と CI の catalog ジョブを参照。

## Phase 04

API main d316c83 から開始。上流 main f1a67f84cb88b1fd71f3251fa2a83ab229c4ed9b の configuration、discovery、workflow に固定版との差分なし。検証対象は引き続き ADR 001 の 10cd0a7。Phase 03 の識別子と schema の分母に変更なし。

Linux Python 3.12 の基本環境で pytest 9/9。固定版 CPU で tests/test_configuration.py が成功し、Conditional・Incompatible・Unknown の3例で判定と推薦を上流と比較。Chromium の Swagger UI で認証後、カタログ、設定検証、互換性判定、推薦の4/4が HTTP 200。実データ照合と学習・最適化は未提供。CI 結果は Phase 04 PR を参照。

## Phase 05

main 3848eb8 から開始。SQLite v2、プロジェクトの競合検出、データセット版と CSV 成果物、プロジェクトを指定した参照照合を追加。Linux Python 3.12 で pytest 15/15、Ruff、wheel ビルド、pip check が成功。実 CLI の HTTP 経由で作成、登録、プレビュー、再起動後の原本取得、シンボリックリンクへの差し替え拒否を確認した。CI の固定版ジョブでは設定検証とデータセットを統合して照合する。

対応形式は UTF-8 CSV のみ。保存・復元確認は CSV 1/1 形式。任意ファイルや学習済みモデルは含まない。数値実行・モデル保存の分母と Phase 03 のカタログ対象は変更なし。次は Phase 06 のモデル構築・学習・予測。

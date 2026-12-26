# Phase 02 実装状況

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

HTTP カタログ 0/571、上記 direct の schema 公開 0/445。native では 1/445 の構築を検証。HTTP 数値実行・永続化・数値 workflow は未提供で、対象操作・保存型・ケースの分母は未確定。health の E2E は 1/1。

## 実行証拠

Debian 13、Python 3.12.14。README の Ruff 2 コマンド、pytest 5/5（test_openapi_and_host_policy、test_invalid_bind 3例、test_cli_health）、wheel ビルド、新規 venv で wheel と dev extra をインストール後の pip check と pytest 5/5 が成功。別環境で上流の固定コミットからビルドし、pip check と監査スクリプトも成功。

開発計画 §14 の上流 Git 以外の公式サイト7件は接続時 403。公式資料の版別照合は保留。この時点での数値機能の範囲は Phase 02 でも同じ。

## Phase 02

main 50ce13a から開始。CLI、Settings、lifespan、SQLite v1、readyz、認証付き info、エラーと要求 ID、ローカル Swagger UI を実装。Linux Python 3.12 で Ruff と pytest 7/7 成功。Chromium で Swagger UI から readyz を実行し 200 を確認。CI は PR の最新結果を参照。worker と数値 adapter は未導入。

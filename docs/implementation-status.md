# Phase 01 実装状況

[完了基準](phase-completion-criteria.md) に対しローカル検証済み。PR の CI 確認まで完了保留（0/15）。API の main は 6f84a5b、開始時の PR と Actions 実行履歴は空。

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

開発計画 §14 の上流 Git 以外の公式サイト7件は接続時 403。公式資料の版別照合は保留。次は Phase 02 の settings、lifespan、ローカル保護、共通エラー、DB migration と Swagger UI。

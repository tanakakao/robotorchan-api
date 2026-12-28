# 変更履歴

## 未リリース

- Notebook に合成 CSV 3件を同梱し、第2章で列定義、回帰と二値分類の学習・予測、多忠実度への切り替えを説明。

## 0.1.0rc1（候補、未公開）

- Phase 15 で全8章の実行可能な Notebook、実 HTTP の再起動シナリオ、将来用スキーマの登録試験、OpenAPI 差分検査、性能測定と運用ガイドを追加。Phase 14 から HTTP 契約の変更は版番号のみ。

- Phase 14 で本文解析前の認証、JSON・ヘッダー検査、ディレクトリの排他制御、停止中の backup コマンド、ハッシュ付き依存ロック、クリーンインストール試験を追加。
- Phase 13 で型付きワークフローと Python HTTP クライアントを追加。SQLite v9 で定義と実行履歴を保存。
- Phase 12 で SQLite v8、拡張操作カタログ、UQ・局所感度・異常検知・回転機械 Twin・閉ループ MPC のジョブと JSON 成果物を追加。

- Phase 11 で予測と獲得値の曲線・面、分類確率、実測値と予測値、Study 履歴、Pareto 前線とハイパーボリュームのデータ API を追加。

- Phase 10 で SQLite v7、実験履歴と実行環境の保存、版指定モデル ZIP、未使用モデルの削除と復元時の整合性検査を追加。

- Phase 09 で SQLite v6 の永続キュー、ジョブごとの spawn、死活監視、cancel_requested、タイムアウト、手動再試行方針を追加。

- Phase 08 で SQLite v5、単目的 Study、ask ジョブ、tell、再起動後の履歴復元と冪等な再送を追加。

- Phase 07 で SQLite v4、獲得関数5種の評価、最適化ジョブ、2目的・整数混合・多忠実度を含む候補生成を追加。

- Phase 06 で SQLite v3、回帰と二値分類の学習ジョブ、版付き NPZ 状態、再起動後の予測を追加。

- Phase 05 で SQLite v2、プロジェクト、版付き CSV データセット、成果物の整合性検査、参照先メタデータ照合を追加。

- Phase 04 で設定と参照の構造検証、互換性判定、順位付けのない候補推薦、POST サイズ制限を追加。

- Phase 03 で認証付きカタログ、上流の詳細と設定スキーマ、固定版 CPU 統合テストを追加。

- Phase 02 で SQLite 初期化、readyz、認証付き info、要求 ID、共通エラー、ローカル Swagger UI を追加。

- Phase 01 でローカル専用 CLI、FastAPI ファクトリ、GET /healthz、OpenAPI 出力を追加。
- wheel の実 HTTP テスト、Windows・Ubuntu CI、Stage 0 の固定版監査手順を追加。

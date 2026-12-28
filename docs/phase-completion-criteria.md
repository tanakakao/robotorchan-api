# 完了判定

Phase 01 では次の証拠を揃える。

1. API リポジトリと上流 main の確認、固定版の公開契約・依存・識別子集計、設計判断を記録する。
2. 数値依存なしで wheel を導入し、CLI 起動、実 HTTP 生存確認、生成スキーマ、危険な bind 拒否をテストする。
3. Windows と Linux の利用手順、制限、変更履歴、実装状況を更新する。
4. 作業ブランチの PR で Ubuntu・Windows の Python 3.11～3.13 の全 CI ジョブを確認する。未実行の組み合わせはサポート済みとしない。

各 Phase で開発計画 §9 の対象機能と §10 の該当試験を対応付け、実行結果と未検証範囲を分けて記録する。数値操作には native 比較、永続化には復元後の同等性、workflow には実 E2E が必要。未解決の必須条件は次 Phase に黙って繰り越さない。

## Phase 02

CLI と lifespan の初期化、DB の再起動・未知版拒否、DB 消失時の 503 と生存確認の分離、認証・Host・Origin・エラー秘匿・要求 ID、OpenAPI の認証定義を tests/test_foundation.py と tests/test_health.py で確認する。Swagger UI から readyz を実行し、Phase 01 と同じ6構成で wheel を検証する。

## Phase 03

tests/test_catalog.py で全登録名、別名、対応状況、詳細と schema リンクを上流と照合し、全設定の schema を取得する。認証拒否、未知名、設定非対応、エンジン未導入を検証する。基本6構成に加えて Ubuntu CPU の固定版統合ジョブを必須とする。

## Phase 04

tests/test_configuration.py で設定の正例、型と参照の不整合、問題設定の矛盾、非対応構成、上流との判定・推薦比較、認証・未導入・サイズ超過を確認する。M1 では Swagger UI からカタログと3操作を実行し、基本6構成と固定版 CPU 統合 CI を確認する。

## Phase 05

tests/test_resources.py と tests/test_foundation.py で v1 移行、CRUD、競合、プロジェクト境界、型・単位、版指定、アップロード上限、パストラバーサル、プレビュー、原本取得、破損・書込失敗と孤立ファイル回収を検証する。実 HTTP で再起動後の再取得を確認し、基本6構成と固定版 CPU ジョブを確認する。

## Phase 06

tests/test_models.py で別プロセスの CLI と実 HTTP、spawn ワーカー、固定版の直接実行を比較する。回帰の潜在・観測予測、二値確率、版指定、再起動、失敗時の旧版保持、成果物改変拒否、冪等性、取消・中断の状態を確認する。基本6構成と Ubuntu・Windows CPU の固定版ジョブを確認する。

## Phase 07

tests/test_optimizations.py の独立 CLI で制約付き単目的、2目的、能動学習、整数混合、実験計画、多忠実度の候補を取得し、形状・境界・離散性・入力制約と再評価値を検証する。固定 seed の単目的最小化は独立に学習したモデルの BoTorch 呼び出し、能動学習は posterior の標準偏差と比較する。版・冪等性・再起動・不正要求と、基本6構成および両 OS の CPU 統合 CI を確認する。

## Phase 08

tests/test_studies.py の実 HTTP で二重 ask、並行 tell、キー再送、保留中と評価後の再起動、制約付き提案と FAIL を確認する。取消・中断は保存したジョブ行で検証する。tests/test_models.py で CSV、学習、予測、同じ観測からの提案、結果登録を通す。履歴復元の範囲を明記し、基本6構成と両 OS の固定版 CPU CI を確認する。

## Phase 09

tests/test_queue.py で4並列の取得競合、上限、待機中と実行中の取消、実際の spawn 子の異常終了と次ジョブの成功、時間超過、CLI 起動後の待機ジョブ取得を検証する。既存の学習・最適化・Study の実 HTTP 試験で成果物公開、冪等性、再起動後の状態を確認する。基本6構成と Ubuntu・Windows の固定版 CPU 統合 CI を確認する。

## Phase 10

tests/test_models.py、tests/test_optimizations.py、tests/test_studies.py で3モデル型の再起動後の予測、データ更新・再学習後の旧版 ZIP、実験4操作の出力、履歴の不変性、破損拒否と依存削除を確認する。tests/test_resources.py で認証、参照、ページング、孤立ファイルの回収を確認する。v6 からの移行で既存予測を比較し、基本6構成と両 OS の固定版 CPU 試験を確認する。

## Phase 11

tests/test_visualization.py の独立 CLI で平均・区間を別途学習した native GP と比較し、軸順、観測ノイズ、予測面、分類確率、獲得値、実測値、制約付き前線とハイパーボリューム、過大入力と認証を確認する。tests/test_optimizations.py で多忠実度スライス、tests/test_studies.py で試行番号・最良値・失敗除外・revision を確認する。基本6構成と両 OS の固定版 CPU 統合 CI を確認する。

## Phase 12

tests/test_operations.py で未導入・版不一致・未知の操作・提供予定・境界値・再送・参照保護を確認する。実 HTTP の UQ と感度を別途学習した本体と比較し、MAD の判定と p 値、Twin の全センサー値、MPC の解析解と再起動後の取得を検証する。基本6構成、本体の両 OS、独立拡張の Ubuntu CI を確認する。

## Phase 13

tests/test_workflows.py で実 HTTP の core → UQ と Twin → anomaly、型・循環・必須ポート・プロジェクト・版の検証、再送、再起動後の取得、中断と後続スキップ、取消、クライアントの認証エラーと待機期限を確認する。固定版本体では Ubuntu と Windows、拡張では Ubuntu の実行を確認する。

## Phase 14

tests/test_hardening.py で認証と入力境界、重複起動との排他、停止中の CLI コピーと再コピー、破損時の起動抑止、v8 から v9 への待機ジョブ保持を検証する。ディレクトリリンク試験は OS 権限で作成できる場合に実施する。tests/test_workflows.py で保存分からのモデル予測と結果取得を確認する。CI の基本6構成でハッシュ付きロックからビルドし、新規環境の wheel で pip check と OpenAPI 生成を確認する。

## Phase 15

[開発計画](development-plan.md) §10 の代表5項目を確認する。実計算4項目と将来用の契約試験1項目を区別する。全8章を既存出力に依存せず実 HTTP で実行し、両 OS の本体と wheel、Ubuntu の独立拡張、OpenAPI の完全一致、依存検査を PR の対象 SHA で確認する。性能は Phase 01 の暫定値と比較し、未達を記録する。[リリース判定手順](release.md) と [対応表](implementation-status.md) を確認する。候補の技術検証と公開承認は別に扱う。

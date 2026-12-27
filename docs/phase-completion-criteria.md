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

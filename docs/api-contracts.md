# HTTP 契約

- GET /healthz は 200 application/json で `{"status":"ok"}` を返す。プロセス生存のみを示す。POST は 405。
- GET /openapi.json はパッケージ版を info.version に含む OpenAPI 文書を返す。
- Host 制限違反は 400。業務 API は Bearer 認証必須。

業務ルートは /api/v1 配下とし、破壊的変更には新バージョンと移行手順を必要とする。[開発計画 §6](development-plan.md) のパスを設計基準とし、実装済み範囲は生成スキーマで確認する。

## 共通基盤

GET /readyz は SQLite の schema v3 と履歴を読み取れる場合に 200 と healthz と同じ JSON を返す。不可なら 503。学習ワーカーの起動可否は別途ジョブで確認する。GET /api/v1/info は Authorization ヘッダーに Bearer トークンが必要（不正時 401）。api_version は配布版、engine_version はインストール済み robotorchan の版または null、adapters は登録済み一覧（固定版導入時に robotorchan）。GET /docs はローカル Swagger UI。

各応答の X-Request-ID はサーバー生成。アプリのエラーは code（HTTP ステータス名の小文字）、message、path（検証箇所または null）、request_id を返す。Origin 違反は 403、検証違反は 422、予期しない内部例外は 500。

## 読み取り専用カタログ

全ルートは Bearer 認証必須。未認証は 401、導入済み環境で未知の kind・name や schema 非対応は 404。

| GET | 応答 |
|---|---|
| /api/v1/catalog | available、discovery_kinds、configuration_kinds。上流を import できなければ 200 と false、空の2配列。配下の要求は 503 |
| /api/v1/catalog/{kind} | 名前順の一覧。name、canonical_name、aliases、configuration_status、resolution_status、available、schema_url、runtime_verified、kind |
| /api/v1/catalog/{kind}/{name} | 一覧の各項目と上流の discovery 詳細。設定専用なら discovery は null |
| /api/v1/catalog/{kind}/{name}/schema | 上流の JSON Schema。別名は正式名へ解決。生成はプロセス内で同時2件まで、超過時 429 |

available は個別項目では Discovery の resolved を表す。configuration_only は設定定義だけが存在する。supported、alias_only、base_class_only、unverified と import_unavailable は上流の別々の状態軸を保持する。schema_url が null の項目には設定定義がない。runtime_verified は HTTP 数値実行を検証した場合に限り true となる。

## Phase 04 静的検証

全て /api/v1 配下の認証付き POST。JSON の正例は OpenAPI に収録。エンジン未導入は 503、構造・型・問題設定・参照の不整合は 422。

| ルート | 入力と応答 |
|---|---|
| /configurations/validate | descriptor は上流 v1。bindings は省略時 {}。最上位の登録別名を正式名に変換し、検証済み descriptor、references、descriptor の digest、resources_checked（project_id 省略時は false） を返す |
| /compatibility/check | problem に ProblemSpec の params、model と acquisition に登録名を指定。optimizer と search_strategy は任意。status、reasons、conditions を返す |
| /workflows/recommend | problem のみ必須。判定と同じ4種類の絞り込みを任意指定。各候補の構成名、compatibility、rationale を含む配列を返す。該当なしは空配列 |

bindings は上流 reference_names と過不足なく一致する名前の辞書。各値は resource="dataset"、id、正整数 version、空でない columns 配列。最大256参照、1参照1024列。ID・参照名・選択名は英数字と _ . - の1～160文字。project_id を指定すると、同一プロジェクト内のデータセットの版と列名（重複不可）を照合し resources_checked=true を返す。列型の数理的な適合性、shape、device、ファイルの健全性はこの時点では未確認。検証結果をそのまま実行権限に使わない。

problem の項目は GET /api/v1/catalog/problem/ProblemSpec/schema を参照。q は整数1～1024。組合せの過大な展開を防ぐため auto 指定は拒否する。推薦の同時実行はプロセスあたり2件、超過は 429。非互換や未知の選択は通常の判定結果として 200 とともに返す。

## Phase 05 リソース

すべて /api/v1 配下で Bearer 認証必須。ローカルの単一利用者が全プロジェクトにアクセスできる。ID はサーバー発行。作成は 201、削除成功は 204。時刻は UTC。一覧・プレビューは offset（既定0）、limit（1～100、一覧は既定50、プレビューは20）でページングする。

| メソッドとパス | 操作 |
|---|---|
| GET /projects、POST /projects | 作成日時順の一覧。作成時は name 必須、description 任意 |
| GET /projects/{id}、PATCH /projects/{id} | 取得。変更時は JSON の version に現行版を指定し name または description を更新。版を1増やす |
| DELETE /projects/{id}?version=N | 空のプロジェクトのみ削除 |
| GET /projects/{id}/datasets、POST /projects/{id}/datasets | ID順に各最新版を列挙。登録は multipart/form-data の file と metadata（JSON 文字列） |
| POST /projects/{id}/datasets/{dataset_id}/versions?version=N | 登録と同じ形式で現行版 N に対して新しい版を追加。古い版は不変 |
| GET /datasets/{id} | メタデータ、shape、列、版、artifact_id、バイト数、SHA-256、由来 |
| GET /datasets/{id}/preview | 列順の型付き行配列、総行数、版、offset |
| GET /datasets/{id}/export | 保存した CSV をそのままダウンロード |
| DELETE /datasets/{id}?version=N | 最新版 N の一致を条件に**全版と付随する成果物を削除** |
| GET /artifacts/{id}、GET /artifacts/{id}/content | 各版専用の成果物メタデータと CSV。単独更新・削除は不可 |

データセットの3つの GET は任意の version クエリで版指定でき、省略時は最新。プロジェクトの版は更新競合の検出用で、履歴は保存しない。存在しない版・異なるプロジェクトへの参照は404、更新競合・依存ありは409、要求・表の上限超過は413、列不一致や不正な値は422、読出時の欠損・破損・ストレージ障害は503。

metadata は name、CSV の並びと一致する columns と任意の provenance からなる。各列は name、dtype（float64 既定、int64、string）、role（input 既定、target、constraint、metadata）、unit（任意）。欠損方針は reject 固定。設定の既定値はフォーム全体 1 MiB、データ10,000行、128列、250,000セル。プレビューは上限内の全体を検証してから指定範囲を返す。

## Phase 06 モデルとジョブ

全ルートは /api/v1 以下で Bearer 認証が必要。送信例は README に記載。

| メソッドとパス | 挙動 |
|---|---|
| POST /projects/{project_id}/models | type、dataset_id、dataset_version、inputs、target で不変の構成を登録（201）。この時点で学習しない |
| GET /models/{model_id} | 構成、列順・単位、capabilities、学習済み versions と各版の成果物情報 |
| POST /models/{model_id}/fit | JSON 本文は seed（0～2147483647、既定0）または空のオブジェクト。202 とジョブ、Location を返す |
| GET /jobs/{job_id} | queued、running、succeeded、failed、cancelled、interrupted のいずれか。進捗は null。成功時は version と artifact_id |
| POST /jobs/{job_id}/cancel | 未確定の版の公開を抑止。実行中の native 処理は終了まで CPU を使う場合がある。完了後の取消は409 |
| POST /models/{model_id}/predict | version 必須。points は学習時の列順で1～256点。observation_noise は回帰専用で既定 false。同期応答 |
| GET /artifacts/{artifact_id} と /content | モデル状態のメタデータと SHA-256 検証済み NPZ。復元には元のデータセット版・構成・同じ依存環境も必要 |

Idempotency-Key はサーバー全体で一意の任意ヘッダー。同じモデルと seed の再送は同じジョブを返す。異なる要求での再利用・同一モデルの同時学習は409。再試行は新しいキーを使う。入力制約違反は422、対象なしは404、学習行数超過は413、処理枠不足は429、固定版未導入や復元不能は503。

失敗時の error は dataset_unavailable（元 CSV を確認）、engine_unavailable（固定版を再導入）、fit_or_restore_failed（学習または復元検証の失敗）、worker_failure / worker_unavailable（ワーカー障害）、server_restart（再起動による中断）。既存の成功版は維持する。

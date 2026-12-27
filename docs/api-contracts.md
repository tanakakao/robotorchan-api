# HTTP 契約

- GET /healthz は 200 application/json で `{"status":"ok"}` を返す。プロセス生存のみを示す。POST は 405。
- GET /openapi.json はパッケージ版を info.version に含む OpenAPI 文書を返す。
- Host 制限違反は 400。業務 API は Bearer 認証必須。

業務ルートは /api/v1 配下とし、破壊的変更には新バージョンと移行手順を必要とする。[開発計画 §6](development-plan.md) のパスを設計基準とし、実装済み範囲は生成スキーマで確認する。

## 共通基盤

GET /readyz は SQLite の schema v1 と履歴を読み取れる場合に 200 と healthz と同じ JSON を返す。不可なら 503。worker は未導入。GET /api/v1/info は Authorization ヘッダーに Bearer トークンが必要（不正時 401）。api_version は配布版、engine_version はインストール済み robotorchan の版または null、adapters は登録済み一覧（現在空）。GET /docs はローカル Swagger UI。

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
| /configurations/validate | descriptor は上流 v1。bindings は省略時 {}。最上位の登録別名を正式名に変換し、検証済み descriptor、references、descriptor の digest、resources_checked=false を返す |
| /compatibility/check | problem に ProblemSpec の params、model と acquisition に登録名を指定。optimizer と search_strategy は任意。status、reasons、conditions を返す |
| /workflows/recommend | problem のみ必須。判定と同じ4種類の絞り込みを任意指定。各候補の構成名、compatibility、rationale を含む配列を返す。該当なしは空配列 |

bindings は上流 reference_names と過不足なく一致する名前の辞書。各値は resource="dataset"、id、正整数 version、空でない columns 配列。最大256参照、1参照1024列。ID・参照名・選択名は英数字と _ . - の1～160文字。実リソースの存在、所有権、列型、shape、device は未確認。検証結果をそのまま実行権限に使わない。

problem の項目は GET /api/v1/catalog/problem/ProblemSpec/schema を参照。q は整数1～1024。組合せの過大な展開を防ぐため auto 指定は拒否する。推薦の同時実行はプロセスあたり2件、超過は 429。非互換や未知の選択は通常の判定結果として 200 とともに返す。

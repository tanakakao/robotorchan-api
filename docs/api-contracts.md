# HTTP 契約

- GET /healthz は 200 application/json で `{"status":"ok"}` を返す。プロセス生存のみを示す。POST は 405。
- GET /openapi.json はパッケージ版を info.version に含む OpenAPI 文書を返す。
- Host 制限違反は 400。認証を要する業務 API は未提供。

業務ルートは /api/v1 配下とし、破壊的変更には新バージョンと移行手順を必要とする。[開発計画 §6](development-plan.md) のパスを設計基準とし、実装済み範囲は生成スキーマで確認する。

## 共通基盤

GET /readyz は SQLite の schema v1 と履歴を読み取れる場合に 200 と healthz と同じ JSON を返す。不可なら 503。worker は未導入。GET /api/v1/info は Authorization ヘッダーに Bearer トークンが必要（不正時 401）。api_version は配布版、engine_version はインストール済み robotorchan の版または null、adapters は登録済み一覧（現在空）。GET /docs はローカル Swagger UI。

各応答の X-Request-ID はサーバー生成。アプリのエラーは code（HTTP ステータス名の小文字）、message、path（検証箇所または null）、request_id を返す。Origin 違反は 403、検証違反は 422、予期しない内部例外は 500。

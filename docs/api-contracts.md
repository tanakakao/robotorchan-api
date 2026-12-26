# HTTP 契約

- GET /healthz は 200 application/json で `{"status":"ok"}` を返す。プロセス生存のみを示す。POST は 405。
- GET /openapi.json はパッケージ版を info.version に含む OpenAPI 文書を返す。
- Host 制限違反は 400。認証を要する業務 API は未提供。

業務ルートは /api/v1 配下とし、破壊的変更には新バージョンと移行手順を必要とする。[開発計画 §6](development-plan.md) のパスを設計基準とし、実装済み範囲は生成スキーマで確認する。/readyz は storage・worker の準備状態を判定できる段階まで予約する。

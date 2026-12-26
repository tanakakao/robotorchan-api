# robotorchan-api

Phase 01 のローカル用 FastAPI サービスです。現時点の機能はプロセスの生存確認と OpenAPI 出力です。GPU・外部サービス・数値ライブラリは起動に不要です。

## クイックスタート

リポジトリ直下で Python 3.12 の仮想環境を作成します。

Linux (Bash)

```bash
python3.12 -m venv .venv
source .venv/bin/activate
```

Windows (PowerShell)

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

共通

```sh
python -m pip install -e ".[dev]"
robotorchan-api serve --host 127.0.0.1 --port 8000
```

ブラウザーで http://127.0.0.1:8000/healthz を開くと `{"status":"ok"}` が返ります。
スキーマは /openapi.json で確認できます。ポート使用中なら --port 8001 に変更してください。
Ctrl+C で停止します。データ保存先やトークンはまだありません。

## 開発時の確認

```sh
python -m ruff check .
python -m ruff format --check .
python -m pytest
python -m build --wheel
```

[開発計画](docs/development-plan.md) · [設計と上流監査手順](docs/architecture.md) ·
[HTTP 契約](docs/api-contracts.md) · [安全上の制約](docs/security.md) ·
[実装状況](docs/implementation-status.md) · [変更履歴](CHANGELOG.md)

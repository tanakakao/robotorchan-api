# robotorchan-api

Phase 03 のローカル用 FastAPI サービスです。GPU・外部サービス・数値ライブラリは起動に不要です。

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
robotorchan-api serve --host 127.0.0.1 --port 8000 --data-dir ./workspace
```

ブラウザーで http://127.0.0.1:8000/healthz を開くと `{"status":"ok"}` が返ります。
スキーマは /openapi.json で確認できます。ポート使用中なら --port 8001 に変更してください。
Ctrl+C で停止します。SQLite は workspace/metadata.sqlite3 に残ります。

## Swagger UI での確認

http://127.0.0.1:8000/docs を開き、GET /readyz → Try it out → Execute で 200 を確認します。起動時に表示された Local bearer token file のファイルをローカルのエディターで開き、値だけを Authorize に貼り付けて GET /api/v1/info を実行します。トークンは共有せず、再起動後は新しい値を使ってください。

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

## Phase 03 カタログ

基本サービスだけでも起動できます。カタログを有効にするには Python 3.12 の仮想環境に以下を追加し、サービスを再起動します。Git と初回のダウンロードが必要です。

```sh
python -m pip install torch==2.10.0+cpu --index-url https://download.pytorch.org/whl/cpu
python -m pip install -r requirements-catalog.txt
python -m pip check
python -m pytest tests/test_catalog.py
```

Swagger UI の Authorize 後、GET /api/v1/catalog で種類を確認し、kind に model、name に SingleTaskGP を指定して詳細を取得します。schema_url は同じサーバーの認証付き GET で取得します。初回の読み込みには時間がかかります。未導入時は available が false になります。モデルの学習や推論はまだ実行できません。

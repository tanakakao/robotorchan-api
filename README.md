# robotorchan-api

0.1.0rc1（Phase 15）のローカル用 FastAPI サービスです。GPU・外部サービス・数値ライブラリは起動に不要です。

[全8章の実行ガイド](docs/guide.md) · [対応範囲と検証結果](docs/implementation-status.md) · [性能測定](docs/performance.md) · [OpenAPI](docs/openapi.json) · [リリース判定](docs/release.md)

手元の CSV から試す場合は [第2章のデータ指定とモデル選択](notebooks/02_GP.ipynb) を参照してください。[配合試験と乾燥工程のサンプル CSV](notebooks/data) を同梱しています。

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

Swagger UI の Authorize 後、GET /api/v1/catalog で種類を確認し、kind に model、name に SingleTaskGP を指定して詳細を取得します。schema_url は同じサーバーの認証付き GET で取得します。初回の読み込みには時間がかかります。未導入時は available が false になります。学習・予測は Phase 06 の手順を参照してください。

## Phase 04 設定の静的検証

上記のカタログ依存を導入し、/docs の Authorize 後に Configuration の各操作で Try it out → Execute を選びます。サンプルはそのまま送信できます。

1. POST /api/v1/configurations/validate で SingleTaskGP の入力構造と digest を確認します。参照を使う場合は [開発計画 §6](docs/development-plan.md) の bindings 例で ID を dataset-1 に置き換えます。
2. POST /api/v1/compatibility/check に次の JSON を送ると conditional が返ります。conditions にある事後分布と構築引数の確認が残っています。
3. POST /api/v1/workflows/recommend に同じ JSON を送り、候補と理由を確認します。model と acquisition を省くと上流の既定候補を列挙できます。

```json
{
  "problem": {"purpose": "bayesian_optimization", "q": 1},
  "model": "SingleTaskGP",
  "acquisition": "qLogExpectedImprovement"
}
```

検証ではデータセットを読み込まず、学習・最適化も実行しません。[HTTP 契約](docs/api-contracts.md) に参照の制約と応答形式を記載しています。

## Phase 05 CSV を保存する

既存環境ではサービスを停止し、データディレクトリ全体をバックアップしてから依存を再インストールします。起動時に SQLite v1〜v8 から v9 に移行します。旧版への自動復元はありません。以下は数値エンジンなしで試せます。

1. Swagger UI の Authorize 後、Resources の POST /api/v1/projects に `{"name":"実験1"}` を送り、応答の id を控えます。
2. 下記を UTF-8 の sample.csv として保存します。
3. POST /api/v1/projects/{project_id}/datasets で先ほどの id とファイルを指定し、metadata に下記 JSON を貼り付けて実行します。
4. 返されたデータセット id を GET /api/v1/datasets/{dataset_id}/preview に指定し、2行のデータを確認します。export で元の CSV を取得できます。

```csv
x,y
1,2
3,4
```

```json
{"name":"sample","columns":[{"name":"x","unit":"m"},{"name":"y","role":"target","dtype":"int64"}]}
```

再起動時は同じ --data-dir を指定します。metadata.sqlite3 と artifacts/ は一緒に保管してください。更新・削除の条件と入力上限は [HTTP 契約](docs/api-contracts.md) に記載しています。

## Phase 06 学習と予測

Phase 03 の固定版 CPU 環境を使用します。更新前にサービスを停止し、データディレクトリを丸ごとバックアップしてください。初回起動で SQLite v9 に移行します。同じ保存先を複数サーバーで共有しないでください。

1. Swagger UI の Authorize 後、Phase 05 と同じ手順でプロジェクトを作成し、次の CSV を登録します。
2. POST /api/v1/projects/{project_id}/models に下記 JSON を送り、返されたモデルの id を控えます。dataset_id は実際の ID に置き換えます。
3. POST /api/v1/models/{model_id}/fit に `{"seed":17}` を送信します。再送する可能性があれば Idempotency-Key に操作ごとに異なる値を指定します。
4. GET /api/v1/jobs/{job_id} で status が succeeded になるまで確認します。failed の場合は error を確認します。GET /api/v1/models/{model_id} で版、警告、環境を確認できます。
5. POST /api/v1/models/{model_id}/predict に `{"version":1,"points":[[0.15],[0.65]]}` を送ります。version は成功したジョブの番号を使います。

CSV

```csv
x,y,label
0,0,0
0.2,0.04,0
0.4,0.16,0
0.6,0.36,1
0.8,0.64,1
1,1,1
```

metadata

```json
{"name":"curve","columns":[{"name":"x"},{"name":"y","role":"target"},{"name":"label","role":"target","dtype":"int64"}]}
```

モデル登録

```json
{"type":"SingleTaskGP","dataset_id":"DATASET_ID","dataset_version":1,"inputs":["x"],"target":"y"}
```

回帰は平均と分散を返します。二値分類では type を BinarySingleTaskGPClassifier、target を label にして別のモデルを登録し、同じ手順で学習します。確率の列順は 0、1 です。モデルが参照するデータセットは削除できません。未使用モデルの削除条件は Phase 10 を参照してください。

固定版の独立プロセス試験は `python -m pytest tests/test_models.py` で実行できます。エンジン未導入時は認証と利用不能時の検証までを実行します。

## Phase 07 次に測定する点を選ぶ

Phase 06 で作成した回帰モデルと保存済みの version を使います。起動前にデータディレクトリをバックアップしてください。SQLite v9 への移行は自動です。

1. Swagger UI で認証し、POST /api/v1/models/{model_id}/acquisitions/evaluate に次の入力を送ります。例の y は最大化対象で、観測済みの最大値は 1 です。応答の value は対数スケールの獲得値です。

```json
{
  "version": 1,
  "points": [[0.75]],
  "acquisition": {"type":"qLogExpectedImprovement","direction":"maximize","best_f":1.0},
  "seed": 17
}
```

2. POST /api/v1/projects/{project_id}/optimizations で model_id を実際の ID に置き換え、次の入力を送ります。測定範囲を [0, 1] とし、x が 0.1 以上になるようにして2点を一緒に選びます。

```json
{
  "model_id": "MODEL_ID",
  "version": 1,
  "bounds": [[0.0],[1.0]],
  "q": 2,
  "inequality": {"coefficients":[1.0],"rhs":0.1},
  "acquisition": {"type":"qLogExpectedImprovement","direction":"maximize","best_f":1.0},
  "seed": 17
}
```

3. Location の GET /api/v1/jobs/{job_id} で succeeded を確認します。result.candidates が次の測定候補です。result.value は2点の組に対する1つの値です。最初の評価例の points を候補配列に差し替えて再評価できます。候補は自動で実験や登録に送られません。

探索範囲内で不確かさが大きい点を1つ選ぶ場合は q を 1、acquisition を `{"type":"PosteriorStandardDeviation"}` にします。多目的、実験計画、出力制約、整数混合、多忠実度の指定は [HTTP 契約](docs/api-contracts.md) と [数理契約](docs/numerical-contracts.md) を参照してください。数値エンジン導入後の再現試験は `python -m pytest tests/test_optimizations.py` です。

## Phase 08 測定結果を登録して探索を続ける

固定版 CPU 環境と Phase 05 のプロジェクトを使用します。以下は認証済みの /api/v1 配下の操作です。

1. POST `/projects/{project_id}/studies` に `{"bounds":{"x":[0,1]},"direction":"minimize","seed":7}` を送ります。Phase 06 の回帰データから始める場合は同じ入力列と範囲に合わせ、`history_model_id` に SingleTaskGP のモデル ID を指定します。
2. POST `/studies/{id}/ask` に `{"revision":0}` を送ります。Location を GET し、succeeded になったら result.trial.record.params の条件で測定します。
3. POST `/studies/{id}/tell` に `{"revision":1,"trial_id":"取得した result.trial.id","value":0.42}` を実測値に置き換えて送ります。返された revision で次の ask に進みます。ask と tell には操作ごとに別の Idempotency-Key を付け、通信失敗時は同じキーと本文で再送します。
4. 再起動後は GET `/studies/{id}` の pending_trial_id と revision、GET `/studies/{id}/trials` の履歴を確認します。未評価の候補があれば先に tell します。復元対象は履歴で、乱数・学習・optimizer の途中状態は含みません。

## Phase 09 ジョブを管理する

更新前にサービスを停止し、データディレクトリ一式をバックアップします。同じディレクトリを使うサーバーは1つだけ起動してください。

```bash
robotorchan-api serve --data-dir workspace --max-jobs 4 --job-timeout-seconds 1800
```

学習・最適化・Study の ask は1件ずつ実行します。待機を含めて上限に達すると 429 になります。202 応答の Location を認証付きで GET し、status と heartbeat_at を確認します。progress が null の場合、完了率は不明です。

- 取り消すには POST `/api/v1/jobs/{job_id}/cancel` を送ります。cancel_requested の間はまだ処理中です。cancelled まで状態を確認してください。
- 再起動すると queued は自動で実行されます。実行途中で中断したジョブは interrupted になります。先に GET で状態と error を確認してください。
- 通信失敗時は元の Idempotency-Key で再送します。retryable が true で再計算したい場合は原因を解消し、モデル版や Study の revision を確認した上で、新しいキーを付けて元の操作を送ります。

## Phase 10 実験の記録とモデルを取り出す

更新前にサーバーを停止し、データディレクトリを丸ごとバックアップしてください。初回起動で SQLite v9 に移行し、過去の成功結果も実験履歴から取得できるようにします。旧版で記録していなかった実行環境は null です。

以下は認証済みの /api/v1 配下で操作します。

1. GET `/projects/{project_id}/experiments` で履歴を表示します。成功行の id で GET `/experiments/{id}/export` を呼び、JSON を保存します。checksum はダウンロードしたバイト列の SHA-256 です。
2. GET `/projects/{project_id}/models` でモデルを探し、GET `/models/{model_id}` の versions から保存したい版を選びます。
3. GET `/models/{model_id}/export?version=1` で指定版の ZIP を取得します。実験記録、列定義と単位、学習に使った版の CSV 全列、モデル状態を含むため、元データと同じアクセス制限で保管してください。

ZIP は検査・持ち出し用です。API に ZIP を読み込む機能はありません。復旧には停止中に取得したバックアップ全体と元の固定版環境を使います。モデルを登録し直したい場合、ジョブや Study から参照されていない登録は DELETE `/models/{model_id}` で削除できます。

## Phase 11 グラフ用のデータを取得する

Phase 06 の固定版 CPU 環境と学習済み回帰モデルを使います。Swagger UI で認証し、POST `/api/v1/models/{model_id}/visualizations` に次の JSON を送ります。version は学習済みの版に合わせてください。

```json
{
  "kind": "prediction",
  "version": 1,
  "axes": [{"name": "x", "lower": 0, "upper": 1}],
  "step": 0.05,
  "observation_noise": false
}
```

応答の plot.series[0] に21点の x、平均 y、95%周辺区間の lower と upper が入ります。単位は columns で確認できます。分類モデルで kind を probability に変更する場合は observation_noise を省きます。学習データの実測値と予測値を比較するには `{"kind":"parity","version":1}` を送ります。

複数入力では表示しない列を `"fixed":{"s":0.5}` のように指定します。2列を axes に並べて step の代わりに resolution を指定すると、plot.z の行が2番目の軸、列が1番目の軸です。

- GET `/api/v1/studies/{study_id}/history?revision=2` は完了した観測とそれまでの最良値を返します。現在の revision を使います。
- POST `/api/v1/datasets/{dataset_id}/pareto` は観測済みの2目的を比較します。列名と最大化・最小化の方向を指定してください。

描画はクライアント側で行います。獲得関数や制約の指定例と上限は [HTTP 契約](docs/api-contracts.md) を参照してください。可視化によるデータの変更はありません。

## Phase 12 拡張操作を実行する

サーバーを停止し、データディレクトリ全体をバックアップします。更新後の初回起動で SQLite v9 に移行します。UQ と感度分析は Phase 03 の固定版環境で動作します。異常検知・回転機械 Twin・MPC をまとめて導入する場合は仮想環境で以下を実行してください。個別に導入する場合は requirements-extensions.txt の必要な行だけを別の requirements ファイルにコピーできます。

```bash
python -m pip install -e ".[dev]"
python -m pip install -r requirements-extensions.txt
python -m pip check
robotorchan-api serve --data-dir workspace
```

1. Swagger UI で認証し、GET `/api/v1/catalog/operations` で目的の操作の available と input_schema を確認します。
2. プロジェクトを作成し、POST `/api/v1/projects/{project_id}/operations/mpc.simulate/runs` に次の JSON を送ります。実機に接続せず、積分器の初期値1から3ステップを計算します。

```json
{"plant":"integrator","initial":1,"horizon":1,"steps":3,"input_limit":1}
```

3. 202 の Location を GET します。succeeded になったら result.states はおよそ [1, 0.5, 0.25, 0.125] です。GET `/api/v1/artifacts/{artifact_id}/content` から条件と実行環境を含む JSON を取得できます。

[各操作の入力例](docs/api-contracts.md) と [数値の意味](docs/numerical-contracts.md) も参照してください。外部拡張を導入しなくても基本 API は起動できます。

## Phase 13 Python からワークフローを実行する

Phase 03 の手順で固定版本体を導入し、リポジトリ直下で次を実行します。

```sh
python -m pip install ".[client]"
robotorchan-api serve --port 8000
```

別の端末で同じ仮想環境を有効にして、起動時に表示されたトークンファイルのパスを渡します。

```sh
python examples/workflow.py "<トークンファイルのパス>" --port 8000
```

[サンプル](examples/workflow.py) は新規プロジェクトに合成 CSV を登録し、seed 17 で SingleTaskGP を学習して3点の不確実性を伝播します。実行 ID に続いて平均と分散の内訳を表示します。待機がタイムアウトしても処理は継続します。同じサーバーに接続して Client.run(id) で確認し、停止する場合は Client.cancel(id) を呼びます。

Twin と異常検知の接続には Phase 12 の追加依存を使います。[API 契約](docs/api-contracts.md) と [実行例を含むテスト](tests/test_workflows.py) を参照してください。

## Phase 14 配布前の確認とバックアップ

[導入・復旧手順](docs/operations.md) に Windows と Linux の wheel 検証、依存ロック、更新時の注意点をまとめています。サービスを停止し、未処理ジョブがない状態で、既存のデータと別の新規ディレクトリへ保存します。

```sh
robotorchan-api backup --data-dir ./workspace --destination ./snapshot-01
robotorchan-api backup --data-dir ./snapshot-01 --destination ./restored-01
robotorchan-api serve --data-dir ./restored-01
```

復旧確認には2行目以降を使います。原本とバックアップはそのまま保管します。バックアップは暗号化されないため、本人だけが読み書きできる場所を使ってください。

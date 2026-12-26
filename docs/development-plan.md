# Codex 開発指示書 — Robotorchan Stage 1 / FastAPI

- 作成日：2026-12-27
- 対象リポジトリ（新規予定）：https://github.com/tanakakao/robotorchan-api
- Pythonパッケージ名：`robotorchan-api` / import名：`robotorchan_api`
- 初期リリース目標：v0.1.0（ローカル科学技術計算サービス）
- 開発対象：Stage 1（外部サービス化）。Stage 0のやり直しではない。
- 本書は開発者への実行指示と完了判定基準を兼ねる。エンドポイントや実装構造は提案仕様であり、実コードの公開契約に合わせて検証・調整すること。

## 1. 目的・到達点

robotorchanエコシステムを、クラウドサービスに似た操作性を持つが、インターネット接続を必要としないローカルWebアプリ（将来のrobotorchan-studio）に発展させる。Stage 1ではその計算サービス基盤を作る。REST API・Python HTTPクライアント・将来のWeb UI/MCPから利用可能にする。

最終的には、材料開発、製造データ解析、実験計画、異常検知、デジタルツイン、制御、信頼性解析を、同じプロジェクトのデータ・モデル・実験履歴を再利用しながら実行できることを目指す。

Stage 1のv0.1.0では以下を成立させる。

1. Windows/LinuxのローカルCPU環境でAPIサーバーを起動しSwagger UIから操作できる。
2. プロジェクト作成・データ登録から、GP構築・学習・予測・BO/AL候補提案・ask/tell・結果保存までの一連の操作がHTTPだけで成立する。
3. モデル・獲得関数・Optimizer等をStage 0から動的に列挙し、設定スキーマと互換性を取得できる。
4. 長時間計算をバックグラウンドジョブ化し、状態・進捗・結果・失敗・キャンセルを管理できる。
5. サーバー再起動後にもデータ・成果物・学習済みモデル（サポート範囲内）・Study履歴を再利用できる。
6. オプションの拡張ライブラリをアダプターで統合でき、未インストールでもAPI本体が起動する。
7. 複数の計算を型付き入出力で接続する最小限のワークフローを実行できる。
8. Stage 0で対応する部品を、個別のRESTエンドポイントの量産なしに順次利用可能にする。未実行・非対応機能は正確に表示する。

非対象：ReactなどStudio本体の本格実装、MCP/RAG/LLMエージェントの本実装、クラウド運用や多テナントSaaS、実機制御、アルゴリズムの再実装、任意Pythonコード実行サービス。Stage 1のMPC連携はローカルシミュレーションに限定する。全部の高度な手法や全引数をv0.1.0で保証することも非対象。

## 2. 最重要の開発原則

- **別リポジトリ化**：依存方向は studio → api → 各計算ライブラリ。robotorchan本体はFastAPIに依存させない。拡張ライブラリ同士の循環依存を作らない。
- **BoTorch-first / native API優先**：公開クラス・関数を呼び出す。private API依存、monkey patch、モデル/獲得関数/Optimizerの二重実装、不要なラッパークラスを禁止する。
- **Stage 0を正本とする**：Factory・Registry・Configuration・Compatibility・Reproducibility を再定義しない。API側は通信・参照解決・認可・保存・実行管理を担う。
- **ローカルファースト**：localhost bindをデフォルトとし、外部サービス、Redis、Celery、Docker、GPU、クラウド認証を必須としない。初期はモジュラーモノリス。将来のLAN運用は別途セキュリティ設計が必要。
- **数理契約を守る**：形状、dtype、device、目的の向き、分布・単位、観測ノイズ、制約の種別を明示。fitの失敗や非対応を成功に見せない。デフォルトや意味を無断で変更しない。
- **機能連携**：データやモデルをID・versionで共有し、各機能間のCSV手動変換を前提としない。ただし異なるタスクやモデル型の交換は契約・互換性が成立する場合に限る。
- **開発効率**：過度に細分化せず、原則1 Phaseを1 PRにまとめる。新規実装・テスト・文書・CI確認まで行い、調査報告のみで停止しない。Phase 1も動作する最小コードを含める。
- **安全な変更**：既存の作業・PRを尊重し、mainへの直接push・無断merge・強制push・既存ファイル削除をしない。リポジトリが存在しない場合はローカル初期化し、GitHub作成権限がなければ必要な操作だけ依頼する。書込権限不足でも差分とテスト結果を作る。

## 3. Stage 0との接続：確認済みの現状

2026-12-27に本体mainの以下の公開資料・モジュールを確認した。着手時には必ず実際のmain SHA・配布状況・使用予定バージョンを再確認して記録する。下表は全モデルの動作監査結果ではない。

| 正本 | 確認できた公開API・契約 | Stage 1での使用 |
|---|---|---|
| configuration.py | list_configuration_kinds(), list_configurable_components(kind), configuration_schema(kind, name), validate_config(config), build_component(config, references=..., initial_trials=...), check_workflow_config(...) | descriptorの構造検証・生成・構成互換性 |
| discovery.py | list_components(kind), describe_component(kind, name), configuration_coverage(kind), configuration_parameter_audit(kind, name) | カタログ、canonical名、Alias、設定対応状況 |
| reproducibility.py | configuration_digest(), environment_provenance(), save_configuration(), load_configuration(), save_study_history(), load_study_history(), restore_study(), trial_to_record(), trial_from_record() | 設定・実験由来・対応Study履歴 |
| workflow/ | ProblemSpec、evaluate_components、recommend_compatible_workflows等の公開契約 | 問題要件・構成候補、適合/不適合の根拠 |
| docs/capability_workflow.md | RegistryとConfigurationの正本・runtime validationとの差異 | APIの意味付け |
| pyproject.toml | 本体0.1.0、Python >=3.11、BoTorch >=0.18.1,<0.19、torch >=2.4,<2.16（確認時点） | CIの依存関係を設計する際の出発点 |

確認した資料：
- https://github.com/tanakakao/robotorchan/blob/main/src/robotorchan/configuration.py
- https://github.com/tanakakao/robotorchan/blob/main/src/robotorchan/discovery.py
- https://github.com/tanakakao/robotorchan/blob/main/src/robotorchan/reproducibility.py
- https://github.com/tanakakao/robotorchan/blob/main/docs/capability_workflow.md
- https://github.com/tanakakao/robotorchan/blob/main/pyproject.toml

本体のdocsで明示されているversion 1 descriptor例：

```json
{
  "version": 1,
  "kind": "model",
  "type": "SingleTaskGP",
  "params": {
    "train_X": [[0.0], [0.5], [1.0]],
    "train_Y": [[0.0], [1.0], [0.0]]
  }
}
```

本体は構築時に暗黙のfitや最適化を行わない。build_componentの数値リテラルはCPU float64（分類ラベルはint64）、参照されたTensorはdtype/deviceを維持する。referencesに渡すのはサーバー側で検証済みの実オブジェクトのみ。`{"$ref":"model"}`等はユーザーが任意のコード・URL・ファイルをロードする仕組みにしない。

設定対応率、全引数対応率、実際のHTTP実行検証、数理的妥当性・ベンチマーク性能を区別する。Discoveryのdirect/alias_only/base_class_only/unverified/import_unavailableを保持する。Aliasは正式名に正規化する。Stage 0の過去の100%という識別子対応率をStage 1の実行対応率と混同しない。
Study履歴復元は既存契約では学習済み状態・乱数状態・optimizer状態の完全復元ではない。区別をAPIと文書で明示する。

## 4. リポジトリ・技術構成

```text
robotorchan-api/
  AGENTS.md
  README.md
  pyproject.toml
  LICENSE
  CHANGELOG.md
  src/robotorchan_api/
    app.py                  # create_app(settings), lifespan
    cli.py
    settings.py
    schemas/                # HTTP DTO / resource schemas
    routers/                # /api/v1
    services/               # orchestration, no HTTP dependency
    adapters/               # Stage 0, optional extensions
    storage/                # metadata repositories, migrations, artifact store
    workers/                # job execution, recovery, cancellation
    workflows/              # typed DAG definition and execution
    client/                 # Python HTTP client
  tests/
    unit/
    contract/
    integration/
    e2e/
  examples/
    notebooks/
    http/
  docs/
    development-plan.md
    architecture.md
    api-contracts.md
    numerical-contracts.md
    security.md
    implementation-status.md
    phase-completion-criteria.md
  scripts/
  .github/workflows/
```

- FastAPI + Pydantic v2 + Uvicorn、HTTPX、標準sqlite3または薄い永続化層。DBマイグレーション必須。データ本体はファイル（CSV/Parquet/NPZ等、対応形式を明示）、メタデータ・関連・ジョブ状態はSQLite。Parquet等の追加依存は任意化可能。
- CLI例（目標仕様）：`robotorchan-api serve --host 127.0.0.1 --port 8000 --data-dir ./workspace`。起動コマンド、停止方法、保存場所、Windows手順をREADMEに記載。
- Python 3.11–3.13を検証対象候補とする。実際のtorch/BoTorch/OSの互換組合せをPhase 1で決定。少なくともWindowsとUbuntuのサポートするCPU構成でE2Eを実施。GPUは任意機能としてdevice選択可否を公開する。
- Ruff line-length 100、pytest、型ヒント。Hatchling等、既存ライブラリの慣例に合わせる。ライセンスは本体BSD系との整合性を確認し決定する。
- 開発中の本体機能を利用する場合は固定SHA/リリース版を使用。安易な浮動main依存を配布物に含めない。跨リポジトリ変更が必要なら理由・互換性・対応PRを別途明示。
- optional extrasでanomaly、twin、mpc等を追加可能にする。未公開パッケージ名を推測で依存宣言しない。各リポジトリの公開APIと配布経路を調査する。

## 5. 共通リソースと数理・保存契約

| リソース | 最低限の内容 |
|---|---|
| Project | id、name、description、timestamps |
| DatasetVersion | id、project_id、version、列・shape・dtype・unit・役割、欠損方針、artifact_id、checksum、由来 |
| ModelSpec | descriptor、digest、参照先version、adapter_id、capabilities |
| ModelVersion | id、spec_id、trained状態、学習artifact、学習dataset version、metrics、依存環境 |
| Study | id、problem/space、objective/constraint semantics、descriptor、trial history、revision |
| Trial | id、candidate、入力制約・出力観測・評価状態・timestamps |
| Job | id、project_id、operation、request digest、status、progress（不明はnull）、result_refs、error、attempt |
| Artifact | id、kind、相対ストレージキー、media_type、size、checksum、schema_version、provenance |
| Workflow | id、version、nodes/edges、型付きports、設定 |
| WorkflowRun | id、workflow version、入力version、node jobs、成果物、run status |

すべてのIDは推測困難なUUID等とする。プロジェクト境界、存在、バージョン、参照型・shape・deviceを検証。入力データの更新は新version、学習成功時に新ModelVersionを発行。失敗時は既存の正常versionを壊さない。タイムスタンプはUTC、表示はクライアント側で変換。DBとartifact間の原子性・孤立ファイル回収を設計する。

数値レスポンスはJSONの有限数のみ許す。NaN/Infを暗黙に出力せず、欠損や非有限値について明示的な契約と検証を設ける。小規模配列はJSON、巨大配列はartifact参照（shape/dtype/unit付き）。入出力空間、出力変換、標準化、joint/marginal posteriorの区別、観測ノイズ有無、分類クラス順を保持。可視化に必要なmean/variance/quantile等を提供し、分類や非ガウス事後に正規近似の区間を勝手に適用しない。大きなjoint posterior/covarianceは上限を設ける。

学習済みモデルの保存は型ごとに公開APIを用いて検証する。descriptor + state_dict等の安全なデータ形式を優先し、必要なtransform、likelihood、訓練データ・固定ノイズ、dtype等を保存する。任意pickle/torch.loadによる未信頼オブジェクト復元は禁止。安全に復元できない型はephemeralまたは再学習が必要と明示し、誤って復元済みにしない。乱数seed、依存バージョン、本体SHA、設定digest、参照versionを保存するが、ビット単位の再現性を一律保証しない。

## 6. REST API案

全パスは /api/v1（health/docs等を除く）。OpenAPIを外部契約とし、破壊的変更にはversion変更・移行手順が必要。以下のpathは提案であり一貫性を優先してPhase 1で確定する。

| Method | Path | 動作 |
|---|---|---|
| GET | /healthz, /readyz | liveness / storage・worker準備状態 |
| GET | /api/v1/info | API version、engine version、利用可能なadapter |
| GET | /api/v1/catalog | kinds、利用可能性、対応種別 |
| GET | /api/v1/catalog/{kind} | native component一覧・alias・設定対応 |
| GET | /api/v1/catalog/{kind}/{name} | describe・schema・runtime対応状況 |
| POST | /api/v1/configurations/validate | Stage 0 descriptor構造検証、参照検証 |
| POST | /api/v1/compatibility/check | ProblemSpec/構成の適合・理由 |
| POST | /api/v1/workflows/recommend | native構成候補（性能ランキングではない） |
| GET/POST | /api/v1/projects | 一覧・作成 |
| GET/PATCH/DELETE | /api/v1/projects/{id} | 取得・更新・削除（依存確認） |
| GET/POST | /api/v1/projects/{id}/datasets | 一覧・登録 |
| GET | /api/v1/datasets/{id} | メタデータ・version |
| GET | /api/v1/datasets/{id}/preview | 上限付きページング |
| POST | /api/v1/projects/{id}/models | モデル構成登録 |
| POST | /api/v1/models/{id}/fit | 学習ジョブ発行 |
| GET | /api/v1/models/{id} | 構成・学習version・capability |
| POST | /api/v1/models/{id}/predict | version指定の予測（大規模はjob） |
| POST | /api/v1/models/{id}/acquisitions/evaluate | 獲得関数の評価 |
| POST | /api/v1/projects/{id}/optimizations | BO/AL/実験計画の計算ジョブ |
| POST | /api/v1/projects/{id}/studies | Studyの作成 |
| POST | /api/v1/studies/{id}/ask | 次の候補・pending trial生成（job対応） |
| POST | /api/v1/studies/{id}/tell | 評価結果の確定、revision検証 |
| GET | /api/v1/studies/{id}/trials | 試行・履歴 |
| GET | /api/v1/jobs/{id} | 状態、進捗、結果参照 |
| POST | /api/v1/jobs/{id}/cancel | キャンセル要求 |
| GET | /api/v1/artifacts/{id} | 成果物メタデータ |
| GET | /api/v1/artifacts/{id}/content | 認可済み成果物のダウンロード |
| GET | /api/v1/catalog/operations | adapterの型付き操作一覧（固定ルート優先登録） |
| POST | /api/v1/projects/{id}/operations/{operation_id}/runs | allowlist済み拡張操作のjob |
| POST | /api/v1/projects/{id}/workflows | DAG登録・検証 |
| POST | /api/v1/workflows/{id}/runs | 指定version実行 |
| GET | /api/v1/workflow-runs/{id} | node状態・出力・失敗理由 |

POST作成は201、非同期は202 + job IDとLocation、構造不正422、競合409、未認証401、権限不足403、対象無し404、上限超過413/429（用途に応じて）、利用不能503等。全エラーは安定したcode、message、field/path、request_id、必要な安全なdetailsを返す。内部tracebackはレスポンスに露出させない。処理中の失敗はジョブのerrorへ反映。CRUD、ページング、絞込み、version、削除の参照整合性を共通化する。

### リクエスト例（設計案）

```json
{
  "descriptor": {
    "version": 1,
    "kind": "model",
    "type": "SingleTaskGP",
    "params": {
      "train_X": {"$ref": "X"},
      "train_Y": {"$ref": "Y"}
    }
  },
  "bindings": {
    "X": {"resource": "dataset", "id": "<dataset-id>", "version": 1, "columns": ["x1", "x2"]},
    "Y": {"resource": "dataset", "id": "<dataset-id>", "version": 1, "columns": ["target"]}
  }
}
```

bindingsはAPI独自の型付き参照。サーバーがproject、version、列型、shape、device等を検証してnative references mappingに変換する。descriptorそのものはStage 0のschemaを用いる。最小DTOの追加はよいが設定スキーマ全体を複製しない。OpenAPIと動的JSON Schemaの役割を分離し、将来のReact UIが動的フォームを生成できるようにする。

## 7. ジョブ管理・永続化・セキュリティ

### ジョブ

- 状態遷移：queued → running → succeeded / failed / cancelled / interrupted。cancel_requestedは別フラグ又は明示状態。競合時の優先ルールと終端状態を定義。
- 非同期の計算はHTTPイベントループから分離。初期はSQLiteキュー＋ローカルspawn方式の計算ワーカーを候補とする。CPUワーカー数・Torchスレッド数に上限を設ける。Windowsでのspawn・エントリポイント・停止をテストする。FastAPI BackgroundTasksだけを永続ジョブ機構としない。
- 計算ID・idempotency keyを利用し二重送信を防止（同じキーで異なる入力なら409）。トランザクション/leaseで二重実行を防ぐ。Study ask/tellはrevisionとpending trial IDで重複・並行更新を管理する。
- cancelは協調的キャンセルを優先。native操作が中断非対応の場合は状態を偽装せず、終了時の扱い・強制停止手順を定義。再開はチェックポイント対応処理だけ保証する。再起動でrunningを放置しない。再試行の可否を明示し、勝手に副作用を再適用しない。
- 進捗は実測の反復数等から計算できる時だけ数値化。不明な場合はphase/log/heartbeatを表示する。ポーリングが初期必須、SSEは必要に応じて後で追加。

### セキュリティ（ローカルでも必須）

- 既定127.0.0.1。Origin/Host検証、CORSの限定allowlist、ローカル起動時の秘密token方式等を設計し、悪意ある外部ページからローカルAPIへの操作を防ぐ。秘密やtokenをログ・URLに出さない。UI同一origin配信を将来の選択肢とする。
- 任意import、eval、exec、shell、任意URL取得、任意ファイル読込、未信頼pickle、任意entry point実行は禁止。許可されたcomponent/operationとサーバーが発行した参照のみ利用する。
- upload size、行・列数、tensor次元・要素数、q、反復数、ワーカー数、同時ジョブ数、予測/covarianceサイズに構成可能な制限。巨大入力・深いJSON・パストラバーサル・symlink・ファイル上書きを拒否。入力ファイル名をストレージパスとして信用しない。
- APIには物理設備を操作するエンドポイントを作らない。LAN向けの公開bindを既定にしない。外部アクセスが必要になった場合は別途認証、TLS、認可、監査、リスク評価を設計する。
- ローカルデータは外部へ送信しない。テレメトリや外部AI送信は既定無効。

## 8. 拡張アダプターとワークフロー

アダプターは「計算ライブラリの公開操作をサービスに接続する」薄い層。共通ModelAdapterを無理に全種類に当てはめず、operationベースの入力・出力契約と、必要に応じて専門的な型付きインターフェースを用意する。

各adapterはid、version、dependency status、operation catalog、input_schema/output_schema、resource types、実行可否、prepare/execute、artifact serializationの方針を持つ。インストール済みの明示許可adapterのみ登録し、未インストールはavailability=false。未提供機能をダミー結果で実装しない。

| adapter | 最低限の代表連携（実APIを確認して確定） |
|---|---|
| core UQ / sensitivity | 登録済み回帰モデルを使った不確実性伝播又は感度解析。UQが本体・独立拡張のどちらで提供されるか監査して重複させない |
| anomaly | 時系列/テーブルdataset → 学習・校正済み異常モデル → score / decision artifact。学習・正常校正・評価データの分離 |
| twin | 仮想実験条件 → センサdataset + 実験メタデータ。単位・Fs・時間軸・乱数seed |
| mpc | モデル/シミュレータ + horizon/constraints → 閉ループシミュレーション結果。実機接続非対象 |
| reliability（開発予定） | 将来の故障確率・寿命操作を追加できる契約のみ。未公開実装はモック契約テスト以外で未対応と表示 |
| inverse/sysid等（将来） | 追加時にcoreやHTTP routerを大幅改変しない |

WorkflowはDAG（初期は固定グラフ、循環・実機制御なし）。node input/output portにresource type、schema、shape/unit、project/version等必要な制約を記述。edge存在、型適合、循環、必須入力を実行前確認。topological実行、job・artifact再利用、失敗伝播、skip、cancel、run provenanceを実装する。暗黙型変換は禁止し変換操作を明示。反復BOはStudyのask/tell又は対応operation内部の反復で扱い、DAGに任意ループを導入しない。

## 9. Phase別開発ロードマップ（15 Phase）

各Phaseは実装・テスト・文書・追跡表更新を含む。下記の成果物が実際に動くこと。順番を変更する必要があれば依存関係と理由を記録し、次Phaseを実行できない状態を隠さない。

| Phase | 開発範囲 | 必須成果物・完了判定 |
|---|---|---|
| 01 | Stage 0現状監査・設計・プロジェクト初期化 | main SHA/公開契約/依存/対応範囲表、ADR、AGENTS.md、pyproject、最小create_app、health E2E、初回CI。APIリポジトリ存在と権限を確認 |
| 02 | FastAPI共通基盤 | settings・lifespan・CLI・OpenAPI・version・統一エラー・request ID・ローカルアクセス制御・DB migration。Swagger UIから起動確認 |
| 03 | Discovery / Catalog | 本体公開discovery/configuration APIの動的列挙、schema、canonical名、aliases、availability、runtime coverage。全列挙項目の契約検証・未インストール試験 |
| 04 | Configuration / Compatibility | descriptor validate/参照schema・ProblemSpec/適合判定・推薦API。正例・不正kind/型・未知ref・非対応構成を検証。native結果と比較 |
| 05 | Projects / Datasets / Artifacts基礎 | version付きCRUD、upload/preview/export、列情報・単位、checksum、SQLite/ファイル整合性、サイズ制限・パストラバーサル試験 |
| 06 | モデル構築・学習・予測のthin vertical slice | 実SingleTaskGPをデータから構築、fit、posterior、モデルversion、学習artifact。ジョブ最小構成をここで先行導入し長時間HTTPブロックを避ける。native同等性テスト。代表classificationも続けて検証 |
| 07 | 獲得関数・BO/AL・実験計画 | native設定・optimizer利用、候補と獲得値、bounds/q/目的・制約検証。単目的・多目的・AL・mixed・multi-fidelityの代表ケースを実装と試験、未対応ケース明記 |
| 08 | Study / Ask-Tell | native Study/Trialの利用、pending管理、history、revision/idempotency、停止・再起動後の対応履歴復元。並行tellと二重askの試験。完全再開と履歴復元を区別 |
| 09 | 非同期ジョブ本格化 | persistent queue、worker、progress、cancel、interruption、retry policy、同時実行/資源制限。Windows spawn、worker crash/restart、二重取得の試験 |
| 10 | モデル・成果物・実験履歴管理 | 安全な保存/復元プロトコル、環境由来、model/dataset version、immutable outputs、export、孤立ファイル/依存削除処理。予測の保存前後同等性 |
| 11 | 可視化・結果取得 | 予測曲線/面、獲得関数、parity、Study履歴、Pareto、分類確率などUI向けのデータAPI。固定変数・範囲・step指定、shape/単位、サイズ上限。描画は基本UI側、本体既存データ準備APIを再利用 |
| 12 | 拡張アダプター | operation catalog、型付き契約、オプション依存。UQ/sensitivity、anomaly、twin、mpcの利用可能な代表操作を実動作で接続。将来reliabilityはインターフェースのみ。欠落依存とversion不整合の試験 |
| 13 | ワークフロー・Python HTTP Client | typed DAG、node job、成果物接続・失敗伝播・cancel、client型付きAPIとエラー、polling、timeout、サンプル。core→UQおよび利用可能ならtwin→anomalyのE2E |
| 14 | セキュリティ・堅牢化・配布準備 | 脅威モデル再監査、CORS/Host/token、非信頼入力・ファイル・リソース制限、再起動復旧、マイグレーション、バックアップ手順、依存lock、wheel install |
| 15 | 総合完了判定・Notebook・ドキュメント・リリース候補 | Windows/Linux CPU E2E、全対応表更新、API/理論/実装ガイド、番号付きNotebook、性能計測、OpenAPI snapshot/差分確認、fresh install、v0.1.0候補タグ/リリース手順（公開は承認後） |

### マイルストーン

- M1（Phase 1–4）：Swaggerからカタログ・設定・互換性を利用可能。
- M2（Phase 5–8）：データ→学習→予測→次条件→結果登録。Studioのcore画面開発をここから並行できる。
- M3（Phase 9–11）：長時間ジョブと永続化・可視化データ。
- M4（Phase 12–13）：拡張ライブラリの統合とワークフロー。
- M5（Phase 14–15）：ローカル配布可能なv0.1.0候補。

## 10. 検証計画

### 数理・機能

- seed固定の小規模データでnative呼び出し対HTTP経由の予測mean/variance、候補形状・目的、実装固有の制約を比較する。許容誤差（dtype/device/アルゴリズム別に設定）と根拠を記載。最適化候補の完全一致を不適切に要求せず、値・制約・再現性を比較する。
- 回帰、二値/多クラス/順序分類、multi-output、多目的、混合変数、制約（入力/出力別）、q>1、multi-fidelity、AL、ベイズ実験計画、時系列・物理情報などを対応表に列挙。初期は主要経路を実測し、残りはnative-only/条件付き等の理由を示す。
- 既存で対応する公開モデルを優先。APIのために分類のposteriorを回帰へ変換しない。未対応の専用optimizerやStudy契約を一般optimizerで代替しない。
- APIテストはmockだけでは不十分。実際のrobotorchan/BoTorchを利用した小さな統合テストと独立プロセスE2Eが必須。

### CI・性能

- unit / API contract / core integration / worker / persistence / E2E / optional-extensionを分ける。軽量なPR必須CIと大規模/オプションの定期CIを設定。pytest、ruff check/format、wheel build、clean install、OpenAPI検証。
- WindowsとUbuntu CPU必須。Python版と依存の組合せは実証されたもののみサポート宣言。互換性に問題がある版は理由を記録。
- 不正JSON、NaN/Inf、巨大tensor、越境参照、無効schema、型不整合、未学習モデル、stale revision、存在しないversion、同時更新、job crash、未インストールadapterをテスト。
- 代表ベンチ：起動時間、カタログ応答、ジョブ発行遅延、CPU学習/予測時間（nativeとの差）、メモリ・保存量。測定環境、件数、統計、seedを記録。Phase 1で現実的な性能予算を決め、Phase 15で再測定。未測定を達成扱いしない。

### 代表シナリオ（実測データ不要）

1. 材料開発：合成2D目的関数のGP→制約付きBO→候補評価→tell→履歴・予測表示。API再起動後に継続。
2. 多目的材料設計：2目的の合成データ、Pareto/hypervolume、目的方向と制約検証。
3. GP→UQ/感度分析：学習済みModelVersionを再利用し、入力分布・出力統計・感度結果を登録。
4. 仮想設備：twinが利用可能ならセンサデータ→anomalyスコア→結果保存。MPCは独立した代表的閉ループシミュレーションを実行。連携可否は実際の公開インターフェースに基づく。
5. 将来のreliability/functional GP：拡張操作・設定・成果物型を追加する際にルーター全面改修が不要であることをテスト用adapterで検証。実手法を提供したとは報告しない。

## 11. 対応率・完了判定・ドキュメント

docs/implementation-status.mdにPhase進捗と以下の区分を維持する。分母は本体の固定SHA・依存・対象kindを明記し、canonical名とaliasを二重計数しない。

| 指標 | 定義・完了条件 |
|---|---|
| Catalog coverage | 対象Stage 0識別子に対して列挙・対応状況を返せる割合。対象範囲100%を目標 |
| Schema/descriptor exposure | Stage 0で設定可能なcanonical componentについて検証・schema取得できる割合。対象範囲100%を目標 |
| Runtime coverage | 実際にAPIから構築・実行・出力検証したcomponent/operationの割合。実数と分母、未対応理由を報告。無根拠な100%を要求しない |
| Persistence coverage | 学習済み状態を復元・検証した型の割合。ephemeral等を分離 |
| Workflow coverage | 宣言済み主要E2Eケースの成功件数 / 計画件数。v0.1.0必須ケースは全成功 |
| Phase completion | 全必須受入条件、CI、文書、実動作の証拠を満たしたphase数 / 15 |

文書はREADME、クイックスタート（Windows、Linux）、日本語の理論と実装ガイド、API/adapter追加手順、データモデル・数理契約・セキュリティ、トラブルシューティング、制限事項、変更履歴を整備。理論ガイドでは数理エンジンの既存資料をリンクし、API固有の意味・使い方・落とし穴を説明する。Notebookには章番号（例 01 Quickstart、02 GP、03 BO、04 AL、05 Study、06 UQ、07 Extensions、08 Workflow）、説明、実HTTP呼び出し、seed付き結果、保存・復元例を含め、実行テストを行う。架空の結果や架空のAPI名を実装済みとして記載しない。

## 12. Codexの作業手順

1. 現在の作業ディレクトリとGit状態、AGENTS.md、対象repo、PR/CI、公開APIを確認する。想定repoがなければ新規プロジェクトとしてローカル作成する。既存repoを上書きしない。
2. Phase 1で本書の内容をdocs/development-plan.mdとして反映し、相違点・非対象・依存決定をADRとして残す。計画だけで止めず、起動可能な最小実装、テスト、CIを追加する。
3. 各Phaseの前に最新mainと既存の作業ブランチを確認する。未マージPRがあるなら混乱する新規PRを量産せず、そのPRの修正・テストを優先。独立して進行できる作業は理由と依存を明示する。
4. 既存公開APIの実際のsignatureや契約を調べ、利用例・テストを書く。機能不足は本体PRの提案とAPI側の対応範囲を分離する。
5. 実装後はローカルでlint、format、unit/contract/integrationを実行して修正。CI失敗はログから原因を特定し修正をコミット。単純なフォーマットエラーなら修正後に可能な範囲で関連残作業も進める。
6. 差分、試験コマンド・結果（実行できない場合は理由）、対応率、未対応機能、リスクを記録。作業ブランチにcommitし、権限がある場合push/PRを作成または既存PR更新。確認だけで終了しない。権限・環境制約でpush不可でも実装・検証を残す。
7. 完了判定時に各条件の証拠（テスト名・CI URL・コミットSHA・Notebook等）を示す。CI成功だけ、ファイル作成だけ、mockだけで完了としない。承認なしでmerge/publishしない。

報告フォーマット：
- 対象Phase・目的・対象repo/branch
- 実装した機能（公開API、変更ファイル）
- 実行したテストと結果、CI
- 対応率（分母明記）、完了条件の達否
- コミットSHA・PR URL（未作成なら理由）
- 未対応・技術負債・次Phaseと阻害要因

## 13. Codexに最初に実行してほしいこと

この計画に基づいて **Phase 1を開始すること**。特にStage 0のConfiguration/Discovery/Reproducibility/Workflowを再調査し、ローカルWebサービスの最小構成、health endpoint、CLI・依存・CIの土台まで実装する。新規repoは `tanakakao/robotorchan-api` を候補とする。Phase 1の完了時はPRと試験結果を報告し、次Phaseの実装へ進める状態を作ること。

計画策定時、GitHubの予定repoへの照会は404だった（未作成または未付与の可能性）。実装を開始する前に利用可能な環境と権限を確認すること。本書作成時にはrepo新規作成・コード変更は実施していない。

## 14. 参考資料（Phase 1で対応版の公式文書を照合）

- FastAPI: https://fastapi.tiangolo.com/
- Pydantic: https://docs.pydantic.dev/
- OpenAPI: https://spec.openapis.org/oas/latest.html
- HTTPX: https://www.python-httpx.org/
- SQLite: https://www.sqlite.org/docs.html
- PyTorch serialization: https://docs.pytorch.org/docs/stable/notes/serialization.html
- BoTorch: https://botorch.org/
- robotorchan: https://github.com/tanakakao/robotorchan

上記の外部技術のバージョン・互換性・具体的APIは採用時に公式文書と実環境で確認する。ライブラリ間の接続方式、Phaseの区切り、初期永続化技術は本書での推奨設計であり、実装の根拠に基づく合理的な変更を認める。

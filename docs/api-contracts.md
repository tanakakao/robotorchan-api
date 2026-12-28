# HTTP 契約

- GET /healthz は 200 application/json で `{"status":"ok"}` を返す。プロセス生存のみを示す。POST は 405。
- GET /openapi.json はパッケージ版を info.version に含む OpenAPI 文書を返す。
- Host 制限違反は 400。業務 API は Bearer 認証必須。

業務ルートは /api/v1 配下とし、破壊的変更には新バージョンと移行手順を必要とする。[開発計画 §6](development-plan.md) のパスを設計基準とし、実装済み範囲は生成スキーマで確認する。

## 共通基盤

GET /readyz は SQLite の schema v9 と履歴を読み取れ、キュー監視スレッドが稼働中の場合に 200 と healthz と同じ JSON を返す。不可なら 503。学習ワーカーの起動可否は別途ジョブで確認する。GET /api/v1/info は Authorization ヘッダーに Bearer トークンが必要（不正時 401）。api_version は配布版、engine_version はインストール済み robotorchan の版または null、adapters は依存条件を満たした登録済みアダプターの一覧。GET /docs はローカル Swagger UI。

各応答の X-Request-ID はサーバー生成。アプリのエラーは code（HTTP ステータス名の小文字）、message、path（検証箇所または null）、request_id を返す。Origin 違反は 403、検証違反は 422、予期しない内部例外は 500。

## 読み取り専用カタログ

全ルートは Bearer 認証必須。未認証は 401、導入済み環境で未知の kind・name や schema 非対応は 404。

| GET | 応答 |
|---|---|
| /api/v1/catalog | available、discovery_kinds、configuration_kinds。上流を import できなければ 200 と false、空の2配列。配下の要求は 503 |
| /api/v1/catalog/{kind} | 名前順の一覧。name、canonical_name、aliases、configuration_status、resolution_status、available、schema_url、runtime_verified、kind |
| /api/v1/catalog/{kind}/{name} | 一覧の各項目と上流の discovery 詳細。設定専用なら discovery は null |
| /api/v1/catalog/{kind}/{name}/schema | 上流の JSON Schema。別名は正式名へ解決。生成はプロセス内で同時2件まで、超過時 429 |

available は個別項目では Discovery の resolved を表す。configuration_only は設定定義だけが存在する。supported、alias_only、base_class_only、unverified と import_unavailable は上流の別々の状態軸を保持する。schema_url が null の項目には設定定義がない。runtime_verified は HTTP 数値実行を検証した場合に限り true となる。 sobol の実行確認は Study 経由に限定する。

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
| GET /jobs/{job_id} | queued、running、cancel_requested、succeeded、failed、cancelled、interrupted のいずれか。進捗は null。成功時は version と artifact_id |
| POST /jobs/{job_id}/cancel | 未確定の版の公開を抑止。実行中は cancel_requested を経て子プロセス停止後に cancelled。完了後の取消は409 |
| POST /models/{model_id}/predict | version 必須。points は学習時の列順で1～256点。observation_noise は回帰専用で既定 false。同期応答 |
| GET /artifacts/{artifact_id} と /content | モデル状態のメタデータと SHA-256 検証済み NPZ。復元には元のデータセット版・構成・同じ依存環境も必要 |

Idempotency-Key はサーバー全体で一意の任意ヘッダー。同じモデルと seed の再送は同じジョブを返す。異なる要求での再利用・同一モデルの同時学習は409。再試行は新しいキーを使う。入力制約違反は422、対象なしは404、学習行数超過は413、処理枠不足は429、固定版未導入や復元不能は503。

失敗時の error は dataset_unavailable（元 CSV を確認）、engine_unavailable（固定版を再導入）、fit_or_restore_failed（学習または復元検証の失敗）、worker_crash / worker_unavailable（ワーカー障害）、server_restart（再起動による中断）。既存の成功版は維持する。

## Phase 07 獲得値と最適化

Bearer 認証必須。対象は Phase 06 の保存済みモデル。version は学習済みの版を指定する。入力列の順序と単位はモデル構成に従う。

| POST | 要求・応答 |
|---|---|
| /api/v1/models/{model_id}/acquisitions/evaluate | version、acquisition、points（q 行 d 列）、seed（既定0）。200 で組全体の value と警告カテゴリ warnings を返す |
| /api/v1/projects/{project_id}/optimizations | version、acquisition、model_id、bounds（下限行、上限行）、任意の seed、q、探索条件。202 と Location を返す。Idempotency-Key は fit と共通の名前空間で、要求全体を照合する |

GET /api/v1/jobs/{job_id} の operation は optimize、optimization に入力を保存する。成功時に result が candidates（q 行 d 列）、value、optimizer、warnings を含む。学習版は optimization.version で確認する。新しいモデル版は作らない。ジョブの取消・同一モデルの競合・再起動は fit と同じ扱い。異なるプロジェクトや存在しない版は404、不正な構成は422、ワーカー枠不足は429、評価時の復元・計算失敗は503。非同期失敗時の error は dataset_unavailable または optimization_failed。

### acquisition の入力

| type | 追加フィールドと制約 |
|---|---|
| qLogExpectedImprovement | direction に maximize または minimize。best_f は元の単位で既知の最良値。出力制約を使うときは outcome に model_id、version、upper を指定し、best_f は実行可能な観測から設定する |
| qLogExpectedHypervolumeImprovement | second に model_id と version、ref_point に2要素の参照点。両目的を最大化 |
| PosteriorStandardDeviation | 追加指定なし。q=1 |
| qNegIntegratedPosteriorVariance | mc_points に分散を積分する領域の代表点を1～128行指定 |
| qMultiFidelityLowerBoundMaxValueEntropy | candidate_set に最適値分布を近似する点を1～128行、正の fixed_cost と fidelity_weight、direction を指定。q=1。専用モデルのみ |

2モデルを使う場合、同一プロジェクト・データセット版・入力列順、異なる出力列の SingleTaskGP を指定する。出力制約の第2モデルには role=constraint の列も使用可能。主モデルおよび多目的の両方には target 列が必要。

最適化では q は既定1、範囲1～4。num_restarts は既定3、1～8。raw_samples は既定64、8～256。各次元の下限は上限未満。inequality は coefficients と rhs による各点ごとの線形不等式1本。integer_dim は整数に限定する列の0始まりの番号。2次元以上で連続列を残し、整数列の上下限は整数で最大16水準。整数混合は q=1 に限り、inequality や多忠実度とは併用不可。

## Study と試行

- POST /projects/{project_id}/studies は 201。bounds は英字始まりの英数字と下線（48文字以内）からなる変数名と有限な [下限,上限] の対応で、1〜8次元。direction は maximize（既定）または minimize。seed は 0〜2147483647、既定 0。n_initial_trials は 2〜32、既定 3。inequalities は最大8件。例 `{"bounds":{"z":[0,1],"x":[0,1]},"inequalities":[{"coefficients":{"x":1,"z":1},"rhs":0.5}]}`。
- 任意の history_model_id は同一プロジェクトの SingleTaskGP を指定する。bounds のキー順と inputs を一致させる。元の版付き CSV の全行を COMPLETE として取り込む。128行以上は 413、範囲外や型違いは 422、別プロジェクトは 404。作成時の revision は取込件数に関係なく 0。
- GET /projects/{project_id}/studies は limit（1〜100、既定50）と offset（既定0）で一覧取得。GET /studies/{id} は設定、digest、revision、pending_trial_id、restoration を返す。GET /studies/{id}/trials は番号順の配列。各要素に ID、実効 seed（取込行は null）、UTC 時刻、native record がある。
- POST /studies/{id}/ask は revision 必須。202 と Location、operation=ask のジョブを返す。GET /jobs/{id} の revision は要求時点、成功時の result は更新後の revision と trial。公開時に1件だけ RUNNING になる。既存の cancel エンドポイントを利用できる。中断・取消・失敗は revision を進めない。
- POST /studies/{id}/tell は revision、trial_id、有限な value を指定。評価失敗時は state=FAIL とし value を省く。成功時は 200 と更新後の revision、trial。成功した ask と tell はそれぞれ revision を1増やす。
- ask と tell の Idempotency-Key（任意、1〜128文字）は fit・最適化と共通。再送は元ジョブの現状または元の tell 応答を返す。異なる要求へのキー再利用、古い revision、処理中や未評価中の ask、対象外の trial_id、履歴上限128件到達後の ask は 409。中断した操作をやり直す場合は新しいキーを使う。

## Phase 09 共通ジョブ契約

fit、optimize、ask は共通の GET /jobs/{id} と POST /jobs/{id}/cancel を使用する。project_id、operation、digest（要求識別用）、created_at、started_at、heartbeat_at、finished_at を返す。日時は UTC。未発生・旧版で未記録の日時は null。attempt は未取得で0、取得後は1、旧版で不明なら null。各ジョブ ID の自動再試行はない。progress は null。heartbeat_at は監視側が子の生存を確認した時刻であり、計算の進み具合を表さない。

| 状態 | 取消と再起動 |
|---|---|
| queued | 取消は即時 cancelled。再起動後も順次取得 |
| running | 取消要求を先に確定すると cancel_requested。再起動時は interrupted |
| cancel_requested | 結果の公開を禁止。子の停止確認後は cancelled。停止確認前にサーバーが落ちた場合は次回起動で interrupted |
| succeeded、failed、interrupted | 終端。取消は409 |
| cancelled | 終端。再度の取消も同じ状態を返す |

取消と成功・失敗の競合は SQLite で先に確定した更新を優先する。retryable は failed、interrupted、cancelled で true。新規キーと新規ジョブでの手動再試行を示し、同じ入力での成功は保証しない。エラーには server_shutdown（正常停止時の中断）、server_restart（起動時の回収）、timeout（時間超過）、worker_crash（結果未確定で子が終了）、worker_unavailable（起動・監視障害）がある。

## Phase 10 実験履歴とエクスポート

すべて /api/v1 配下の認証必須ルート。一覧の limit は1〜100（既定50）、offset は0以上（既定0）。

| 操作 | 応答 |
|---|---|
| GET /projects/{project_id}/models | 登録順の降順でモデル設定を返す。各版は GET /models/{model_id} の versions で取得 |
| DELETE /models/{model_id} | 未使用の登録を削除し204。ジョブがある場合は失敗・取消済みも含め409。Study の history_model_id からの参照も409 |
| GET /projects/{project_id}/experiments | fit、optimize、ask、tell を作成時刻の降順で返す。resource_id はモデルまたは Study。非同期操作の id はジョブ ID と同じ。tell は登録単位の ID を持つ |
| GET /experiments/{experiment_id}/export | 成功時の JSON。ETag は引用符付き SHA-256。履歴行の checksum は同じハッシュで、出力がない場合は null |
| GET /models/{model_id}/export?version=1 | 正の版番号が必須。application/zip で experiment.json、dataset.json、training.csv、state.npz を返す |

実験 JSON の schema_version は1。experiment は所有先、対象、操作、要求 digest、時刻と状態、runtime は実行時の環境、inputs はモデル・データの設定または Study の設定と要求 revision、output は実行結果。fit の output は学習版メタデータ、optimize は候補生成結果、ask と tell は確定時の revision と試行。ask の記録は後続の tell で変化しない。旧版からの移行行では runtime は null。fit の保存済み依存版は output.environment から取得できる。

不明な ID・版と未成功の実験出力は404、入力形式不正は422、保存内容の検証失敗は503。失敗・中断は一覧の status と error で調べる。モデル ZIP に他の版や別の実験は含めない。

## Phase 11 可視化データ

認証必須。すべて /api/v1 配下で、同期的に JSON を返す。plot の曲線と散布図は series ごとに name、kind、shape=[n]、x、y、任意の区間を持つ。面は x、y、z、shape=[ny,nx] を持ち、z[j][i] は (x[i], y[j]) の値。タイトルとラベルは上流の値。列名と単位は parameters と columns を照合する。warnings は警告の型名。

### POST /models/{model_id}/visualizations

学習済み version と kind が必須。parity 以外は axes に1〜2個の {name, lower, upper} を指定し、残りの全入力を fixed の列名と値で固定する。軸の重複・固定との重複は不可。範囲は有限で下限未満の上限や同値を許さない。1次元は resolution（2〜256、既定100）または正の step（2〜256点）。step が割り切れない場合は上限内の最後の点まで。2次元は両軸共通の resolution（2〜32、既定24）。入力は学習時と同じ単位で、多忠実度の最終入力は [0,1] 内。

| kind | 対応モデルと追加指定 |
|---|---|
| prediction | 回帰・多忠実度。observation_noise の既定は false。曲線は平均と95%周辺区間。面の statistic は mean（既定）、variance、std |
| probability | 二値分類。曲線はクラス0と1の順。面では class_index に0または1を必ず指定 |
| parity | 回帰・多忠実度。version と kind だけを指定し、学習版の実測値と予測平均、恒等線を返す |
| acquisition | 目的列の SingleTaskGP。acquisition は PosteriorStandardDeviation または出力制約なしの qLogExpectedImprovement。seed の既定は0。各点を独立に q=1 で評価 |

例として x と s の2入力を持つ回帰モデルで次の要求を使える。

```json
{"kind":"acquisition","version":1,"axes":[{"name":"s","lower":0,"upper":1},{"name":"x","lower":0,"upper":1}],"resolution":16,"acquisition":{"type":"qLogExpectedImprovement","direction":"minimize","best_f":1},"seed":0}
```

### POST /datasets/{dataset_id}/pareto

版指定した CSV の数値 target 列を2つ使う。任意の constraint は数値 constraint 列に対する上限（等号を含む）。2目的の方向を個別に指定する。reference_point は元の単位・目的順で、指定時は hypervolume に行順の推移も返す。前線だけの場合は512行まで、推移付きは128行まで。

```json
{"version":1,"objectives":[{"name":"y","direction":"maximize"},{"name":"cost","direction":"minimize"}],"constraint":{"name":"limit","upper":0},"reference_point":[0,5]}
```

### GET /studies/{study_id}/history?revision=6

現在の revision を指定。COMPLETE の試行番号と観測値、目的方向に沿った累積最良値を返す。保留・失敗は除外する。試行番号は詰め直さない。Study には目的単位の独立した設定がない。

対象 ID・版なしは404、古い revision または完了試行なしは409、行数超過は413、列・軸・分解能・モデル型などの不正は422、同期枠の飽和は429、固定版未導入や復元・計算失敗は503。

## Phase 12 拡張操作

GET /api/v1/catalog/operations は固定ルートで、adapter_id、操作 id、契約 version、必要なパッケージ版・Git SHA、検出した依存版、resource_types、input_schema と output_schema を返す。status は available、missing、incompatible、planned のいずれか。available=true は配布メタデータ上で依存条件を満たすことを表す。reliability は将来枠で実行不可。

POST /api/v1/projects/{project_id}/operations/{operation_id}/runs は認証、Idempotency-Key、202 と Location、GET /jobs/{id}、POST /jobs/{id}/cancel の共通契約に従う。下記は各操作の本文例。参照 ID は同一プロジェクト内のものに差し替える。

| operation_id | 本文 | 結果 |
|---|---|---|
| uq.propagate | `{"model_id":"MODEL","version":1,"points":[[0.2],[0.8]]}` | mean、variance、input_variance、conditional_variance |
| sensitivity.local | `{"model_id":"MODEL","version":1,"points":[[0.2],[0.8]]}` | 入力列名と各点の gradients |
| anomaly.mad | `{"training":{"dataset_id":"TRAIN","version":1},"calibration":{"dataset_id":"CAL","version":1},"evaluation":{"dataset_id":"TEST","version":1},"features":["acceleration"],"alpha":0.05}` | 評価行順の score、p_value、decision、support、reason |
| twin.rotor | `{"rpm":1800,"sampling_rate_hz":5000,"samples":32,"frequency_hz":43,"amplitude_n":1,"noise_std":0.01,"seed":7}` | センサー CSV の dataset_id、version、artifact_id、標本数、標本化周波数と単位 |
| mpc.simulate | `{"plant":"integrator","initial":1,"horizon":1,"steps":3,"input_limit":1}` | time_s と states は steps+1 個、actions は steps 個 |

成功時のジョブ直下の artifact_id はジョブ ID と同じで、GET /artifacts/{id}/content と GET /experiments/{id}/export で同じ操作 JSON を取得できる。schema_version=1、入力 request、結果 result、runtime、警告名を含む。Twin の result.artifact_id は別の CSV を指す。GET /projects/{project_id}/experiments には各操作名で履歴が残る。

未知の操作・参照や別プロジェクトは404、キー再利用の衝突や参照中の削除は409、データ行数上限は413、不正な型・列・次元は422、枠不足は429、未導入・不整合・提供予定は503。取得後の依存欠落は dependency_unavailable、参照読込障害は resource_unavailable、その他の計算失敗は operation_failed として記録する。

## Phase 13 ワークフロー

すべて /api/v1 配下で Bearer 認証が必要。既存の構成候補推薦とは別に、実行するノードと接続を明示する。

| メソッドと経路 | 本文と結果 |
|---|---|
| POST /projects/{project_id}/workflows | Graph を登録。201 で id、project_id、version、created_at と定義を返す |
| GET /workflows/{workflow_id} | 登録した不変の定義を取得。初版は1。変更時は新規登録 |
| POST /workflows/{workflow_id}/runs | `{"version":1}` を指定。202 と Location、実行状態を返す |
| GET /workflow-runs/{run_id} | 定義の ID、版、プロジェクト、開始・終了日時、status とノード ID 別の nodes を返す |
| POST /workflow-runs/{run_id}/cancel | 本文なし。未投入分の停止と子ジョブの取消を要求 |

登録例の model_id は同じプロジェクトの登録済み SingleTaskGP の ID に置き換える。

```json
{
  "nodes": [
    {"id":"fit1","operation":"fit","model_id":"0123456789abcdef0123456789abcdef","seed":17},
    {"id":"uq","operation":"uq.propagate","points":[[0.5],[1.5]]}
  ],
  "edges": [{"source":"fit1","output":"trained","target":"uq","input":"model"}]
}
```

- fit の trained を uq.propagate の model に接続。twin.rotor の acceleration は anomaly.mad の training、calibration、evaluation に接続できる。3入力には条件が異なる同一サンプリング周波数の Twin を1つずつ指定する。Twin のパラメーターは Phase 12 と共通。MAD には alpha と任意の scale_floor を指定する。
- 実行の Idempotency-Key は既存ジョブと共通で1〜128文字。同一キーと定義版の再送では元の実行 ID を返す。別用途への再利用・版不一致は409。参照不明・別プロジェクトは404、グラフ不正や次元不一致は422、実行枠不足は429、依存不足は503。
- 各ノードは waiting からジョブ状態に進む。job_id で /jobs/{id}、artifact_id で /artifacts/{id}/content を参照。後続への出力は resource_id と version に学習モデルまたはセンサー CSV の版を記録する。失敗時は error を確認する。依存先の失敗は skipped と dependency_failed。独立ノードは続行する。
- 実行全体は running から succeeded または failed に遷移する。取消要求時は必要に応じて cancel_requested を経て cancelled になる。成功済みの成果物は残る。完了後の成功・失敗への取消は409。
- Python の robotorchan_api.client.Client は同期式。project、upload、model、register、definition、start、run、wait、cancel、job、artifact を提供する。job はワークフローの子ジョブ用。HTTP エラーは APIError の status、code、path、request_id で確認する。接続障害は httpx の例外、wait の期限超過は TimeoutError。待機は既定300秒、間隔0.5秒、通信タイムアウト30秒。失敗と取消も終端状態として返す。

## Phase 14 受信条件

/api/ の未認証・重複 Authorization は本文解析より先に401。Host のポート範囲は1〜65535。重複 Content-Type と identity 以外の Content-Encoding は400。POST・PATCH・PUT の本文はマルチパート境界を含め既定1 MiB、CLI の --max-body-bytes で1〜16777216バイトに指定でき、超過は413。JSON とアップロードの metadata は UTF-8、コンテナの深さ32以下。重複キー、非有限数、不正な Unicode、構文違反は422。検証エラーの path は body や query など入力元だけを返す。応答に X-Content-Type-Options を nosniff で付ける。バックアップはローカル CLI 専用。

## Phase 15 契約の固定

0.1.0rc1 の [OpenAPI スナップショット](openapi.json) は FastAPI の登録経路と型を記録する。検査・更新は [リリース判定手順](release.md) に従う。計算ライブラリに依存する動的メタデータは /api/v1/catalog と /api/v1/catalog/operations で確認する。planned は実行不可で、入力・成果物スキーマが提示される場合にも実行可能とは限らない。

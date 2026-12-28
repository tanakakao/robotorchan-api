# ADR 001 — ローカル API と Stage 0 の境界

採用。単一プロセスの FastAPI ファクトリを Uvicorn CLI から生成する。初期の生存確認には状態が必要ないため、DB・worker・settings は導入時に追加する。ルートは HTTP と DTO 変換に限定し、今後のユースケースは FastAPI 非依存の service に置く。service は adapter 経由で公開数理 API を利用し、storage はメタデータと成果物、worker は長時間実行と復旧を担当する。Studio への逆依存や API 独自の数理レジストリを作らない。

## 依存と監査

API の基点は main 6f84a5b。上流 [main の検証時点](https://github.com/tanakakao/robotorchan/tree/10cd0a796b4585e8de81405e16e70f77b3d5be48) の pyproject は robotorchan 0.1.0、Python >=3.11、torch >=2.4,<2.16、BoTorch >=0.18.1,<0.19。PyPI のプロジェクト JSON は 404 のため Git の固定 SHA を使う。Phase 01 の数値検証基準は Linux CPU、Python 3.12、torch 2.10.0+cpu、BoTorch 0.18.1。Windows の数値互換性は未確認。追加拡張は導入しない。上流は BSD-3-Clause。API のライセンスは権利者の確認まで保留し、配布しない。

リポジトリ直下から専用の新規環境で実行する例（Linux）。

```bash
python3.12 -m venv /tmp/ro-audit
source /tmp/ro-audit/bin/activate
python -m pip install torch==2.10.0+cpu --index-url https://download.pytorch.org/whl/cpu
python -m pip install botorch==0.18.1 'robotorchan @ git+https://github.com/tanakakao/robotorchan.git@10cd0a796b4585e8de81405e16e70f77b3d5be48'
python -m pip check
python scripts/audit_stage0.py
```

通常の軽量 CI ではこの大きな CPU 依存を要求しない。上流更新時に SHA、依存範囲、[数理契約](numerical-contracts.md)、集計表を同時に再確認する。

## 性能予算（暫定）

Phase 15 の[実測と評価](performance.md)を参照。

ローカル CPU、単一クライアント、seed 0 で起動から初回 health まで 5 秒、全カタログ 1 秒、ジョブ受付 250 ms を目標とする。起動は新規プロセス、後二者はウォームアップ後に各20回の p95 を記録する。小規模 GP（100行、2変数、予測100点）の fit と予測は同条件 native の各1.5倍以内、追加 RSS 256 MiB 以内を目指す。Phase 15 で環境を記録して再評価する。

## ADR 002 — 起動と保存

CLI で Settings を確定し、create_app に渡す。lifespan 開始時に metadata.sqlite3 を BEGIN IMMEDIATE で初期化し、PRAGMA user_version と migrations を同一トランザクションで更新する。未識別の既存テーブルや未知の版は上書きせず起動を中止する。接続は操作ごとに閉じ、readyz は読み取り専用で再確認する。Swagger UI は OpenAPI 3.1 に対応する swagger-ui-py の静的ファイルのみを配信する。

## ADR 003 — 読み取り専用カタログ

最初の認証済み要求で上流を読み、公開 ComponentKind と list_configuration_kinds の和集合を扱う。kind ごとに list_components と list_configurable_components を統合し、describe_component の結果をプロセス内で再利用する。エンジンの変更後は再起動する。ユーザー入力を import に使わない。設定だけの種類も公開し、独自の登録表は持たない。configuration_schema は再帰定義を含み1件数 MB になるため別ルートで都度生成し、同時生成数を制限する。

## ADR 004 — 静的判定と実行の分離

configuration_routes は認証済み HTTP DTO と要求制限を担当する。configuration は既存 catalog による別名解決と上流公開 API の呼び出しに限定する。ProblemSpec のパラメーター定義は上流に集約し、HTTP では組合せ上限だけを追加する。実データを解決する工程は保存機能の実装後に独立させる。

## ADR 005 — SQLite と不変な CSV

SQLite v2 に projects、datasets、artifact_namespace を追加。SQLite の外部キーでプロジェクト削除を制約し、データセットの (id, version) を主キーとする。artifact_id は一意。成果物と版が一対一なので同じ行に情報を保存する。相対キーは artifacts/ 配下で DB 固有の乱数と成果物 ID からのみ導出する。

書き込みでは BEGIN IMMEDIATE 内で版を照合し、排他作成したファイルの flush と fsync（POSIX では親ディレクトリも同期）後にメタデータをコミットする。削除順は逆。途中停止では未参照ファイルが残り得るため、起動時に同じ書き込みロック下で専用名前空間内の未参照 CSV だけを回収する。DB とファイルシステムをまたぐ単一トランザクションはない。欠損・破損は内容の読み出し時に検出し、バックアップからの復旧が必要。readyz は全成果物を走査しない。

## ADR 006 — 最小学習ワーカーと不変なモデル状態

SQLite v3 の models から datasets の複合キーを外部参照する。jobs は要求の重複を検出し、spawn した1プロセスで学習と小規模予測を処理する。Torch の演算スレッドは1、待機を含め最大4件。HTTP イベントループで最適化しない。再起動時は未完了ジョブを interrupted にし、自動再実行しない。データディレクトリごとに1サーバーを前提とする。ワーカーの自動再生成と処理途中の中断は Phase 09 の課題。

上流 build_component にはサーバーで生成した descriptor と CPU Tensor のみ渡す。state_dict の数値配列を NPZ に格納し、allow_pickle=False と strict=True で再構築する。小規模な状態を trained の BLOB に格納し、版の発行とジョブ成功を同じトランザクションで確定する。CSV はチェックサムで固定し、モデルの状態には尤度・変換バッファも含める。構成、環境、状態を復元可能な範囲で保持し、最適化途中の状態や RNG の再開は提供しない。

## ADR 007 — 獲得関数と候補生成

Phase 06 と同じ学習版・元 CSV・依存環境を使う。optimization_contracts が入力を制限し、optimization がプロジェクト境界、列順、版、次元を検証する。acquisition_native はサーバー管理のモデル・射影・制約だけを参照に渡し、公開 descriptor と上流の optimizer で計算する。Phase 06 の復元処理は予測と共用する。

SQLite v4 の optimizations は job_id をキーとし、正規化した要求を jobs と同時登録する。結果と成功状態も同時に確定する。学習と同じ spawn ワーカーを使い、取消・中断後には候補を公開しない。小規模な獲得値の評価はワーカーで処理し HTTP は同期応答する。候補の生成だけでは観測・データセット・モデル版を変更しない。

## Phase 08 履歴を単位とする復元

SQLite v5 の studies は上限128件の順序付きスナップショットを保持する。公開 trial_to_record / trial_from_record と build_component の initial_trials を使う。study_requests はモデルを必須とする jobs と分離し、HTTP のジョブ参照・取消、実行枠と spawn プールを共有する。BEGIN IMMEDIATE でキーと revision を照合し、ask の予約を直列化する。計算中は書込ロックを解放し、running のときだけ成功状態と履歴を同時に確定する。tell は再構築後にキーと revision を再確認する。起動時に未完了ジョブを interrupted にし、確定済みの RUNNING 試行は評価待ちとして残す。

## ADR 009 — 永続キューとプロセスの寿命

Phase 06〜08 のプロセス共有と再起動時の扱いを変更する。SQLite v6 の executions に受付順、ジョブ ID、対象テーブル、監視日時を保存し、状態の正本は jobs と study_requests に維持する。要求とキューへの登録は同一トランザクション。v5 の未完了行も移行する。監視スレッドは通知または定期走査で起動し、BEGIN IMMEDIATE 内で実行中の有無を確認して先頭の queued を running にする。実行結果と成功状態は同じトランザクションで確定し、終端時刻はトリガーで記録する。

非同期処理は毎回新しい spawn 子プロセスで行う。起動コストと引き換えに障害や強制停止の影響を1件に限定する。終了を確認してから次を起動する。同期予測・獲得値評価は別の1プロセスのプールを共有する。データディレクトリごとに単一サーバーを前提とし、複数ホスト間での所有権移転は扱わない。

確定済みの成果物・Study 履歴は維持する。起動時に running と cancel_requested を interrupted として回収する。取得済み操作には自動再試行もチェックポイント復元も行わない。queued は受付済みの初回実行を待つ。

## ADR 010 — 実験結果の固定と版指定エクスポート

SQLite v7 の experiment_history ビューで jobs と study_requests を横断する。成功確定と同一トランザクションで outputs に JSON バイト列と SHA-256 を挿入する。主キーは非同期ならジョブ ID、tell なら要求 ID。更新・上書き用 HTTP 操作は設けない。v6 以前の成功行は移行時に保存済み情報から生成する。記録のない当時の Python や OS を移行時の値で補完しない。

モデル状態は trained の BLOB、学習版 CSV は従来の管理ファイルに保持する。版と参照を固定してチェックサムを照合し、エクスポート時に固定ファイル名・固定日時で ZIP をメモリ内に作る。サーバーに ZIP の複製や一時ファイルを残さない。CSV の書込・削除中断による孤立ファイルは従来の専用名前空間内で起動時に回収する。データセットの削除はモデルの外部キー、モデルの削除はジョブの外部キーと Study 参照の検査で保護する。Study 作成側も書込時にモデルの存在を再確認する。

## ADR 011 — 描画と数値データの分離

固定版の可視化準備関数が返す PlotData と FieldPlotData の to_dict を有限値の型付き応答に変換する。画像生成や描画用ライブラリの導入は不要。モデル・CSV は版を指定して検証し、Study は同じ読取トランザクションから revision と試行を取得する。計算は予測と同じ同期 spawn プールと受付枠を使う。可視化の取得ではジョブ、実験記録、ファイルを追加しない。

## ADR 012 — 拡張操作を既存のジョブに統合する

operation_contracts.py が固定の操作名、版、依存の配布情報、入力・出力型を保持する。公開操作の発見に数値パッケージの import を必要としない。operation_native.py で各操作が必要な公開関数を遅延 import する。UQ と感度解析は固定版の本体に含まれる。外部3パッケージは requirements-extensions.txt の Git SHA を使い、専用の Ubuntu CI では本体なしで検証する。

SQLite v8 の runs は要求、状態、プロジェクト、学習版への参照を保持し、run_datasets は入出力のデータ版とハッシュを保持する。executions の取得順を維持して対象を拡張し、キューと実験履歴のビューを更新する。結果 JSON は outputs に格納する。Twin が作る CSV も同じ書込トランザクションで公開する。ロールバック時のファイル回収は既存の起動処理を使用する。取消、停止、タイムアウトと再送は Phase 09 の規則を適用する。

## Phase 13 固定 DAG の実行

SQLite v9 は workflows に不変の定義、workflow_runs にノード状態と実行キーを保存する。既存の単一ワーカーが子ジョブを実行できるよう、親はワーカーを占有せず、Dispatcher がジョブを取得する直前に進行する。トポロジカル順に各実行から一度に1件だけ投入し、子の予約と親への ID 保存を同一トランザクションで確定する。キュー満杯時は次の取得機会まで待つ。

再起動時は待機中の子を再利用する。取得済みの未完了ジョブは interrupted とし、自動再計算しない。成功した子からは確定版を読み、複数の後続でも同じ出力を使う。別の実行への計算結果の自動流用は行わない。Python クライアントは型定義を共有し、すべて HTTP 経由で要求する。

## Phase 14 データディレクトリの所有権

同じディレクトリに対する二重の復旧と子ジョブ取得を防ぐため、filelock の OS ロックを SQLite 移行より先に取得し、ディスパッチャーの終了後に解放する。ロックファイルの存在だけでは判定しない。SQLite のトランザクション外にある CSV も対象になるため、停止中の backup は同じ排他制御で DB のスナップショットと参照 CSV のみを新規ディレクトリに転送する。復旧は検査した保存分を別の場所へ複製して行う。スキーマは v9 を維持する。

## Phase 15 契約と検証を分離する

OpenAPI は数値ライブラリを導入していない環境でも生成できる静的な経路・型の記録とする。上流の部品と依存状態は実行時に変わるため、固定版本体との一覧照合で別途検証する。将来の契約を試す場合はサーバー側で operation_router に planned のみを渡す。重複 ID と実行可能な項目の注入を拒否し、ワーカーの許可リストは変更しない。

Notebook とベンチマークは配布パッケージの外に置き、CLI に HTTP で接続する。計測時の本体直接呼び出しは比較用の別プロセスに限定する。Jupyter、psutil は基本サービスの必須依存に含めない。

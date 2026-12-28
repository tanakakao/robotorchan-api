# Phase 15 実装状況

## 0.1.0rc1 の対応表

Phase 14 のマージ d12bfde から開始。調査時の上流 main は 77998e52486d148c4252db6b16e9df699138dfa1。計算と集計には [本体 0.1.0 の固定版](https://github.com/tanakakao/robotorchan/tree/10cd0a796b4585e8de81405e16e70f77b3d5be48)、torch 2.10.0+cpu、BoTorch 0.18.1 と [拡張の固定 SHA](../requirements-extensions.txt) を使用した。下記は API の現行範囲。後半は各 Phase 当時の記録。

| 指標 | 確認した件数 | 判定の根拠 |
|---|---:|---|
| カタログ識別子 | 651/651 | Discovery 571 と設定専用80。test_catalog で上流一覧・詳細・状態を照合 |
| 設定スキーマ公開 | 525/525 | 直接設定可能な445 と設定専用80。別名124と基底のみ2を除外。全スキーマ取得と種類の照合。個別設定の構築成功数ではない |
| モデル実行 | 3/279 | SingleTaskGP、BinarySingleTaskGPClassifier、SingleTaskMultiFidelityGP |
| 獲得関数実行 | 5/114 | qLogExpectedImprovement、qLogExpectedHypervolumeImprovement、PosteriorStandardDeviation、qNegIntegratedPosteriorVariance、qMultiFidelityLowerBoundMaxValueEntropy |
| 最適化実行 | 2/36 | botorch と Study 内の sobol |
| その他の Discovery 直接設定対象 | search_strategy 0/14、model_proposal 0/2 | 単独の数値実行は提供しない |
| 学習状態の保存・復元 | 対応対象3/3型 | 回帰・二値分類は CLI 再起動後の比較、多忠実度は保存後に別ジョブで再構築して提案 |
| 拡張実行 | 計画4領域の代表5/5操作 | UQ、局所感度、MAD、回転機械 Twin、閉ループ MPC。reliability は予定のみ |
| 固定 DAG | 2/2経路 | 学習→UQ、Twin 3系列→MAD。test_core_workflow、test_twin_workflow |
| Notebook | 8/8章 | [実行ガイド](guide.md)。各章を新規カーネルから実 HTTP で実行 |

Phase 15 後の Notebook 更新では、配合試験と乾燥工程の合成 CSV 3件を追加した。Linux Python 3.12 で全8章を再実行し、第2章の標準設定で回帰と二値分類、差し替え設定で強度の回帰と多忠実度 GP の学習・予測・保存版の再取得を確認した。API の実行対象と契約に変更はない。

### 用途別の範囲

| 用途 | 実行できる範囲 | 制約・対象外 |
|---|---|---|
| 回帰・分類 | 単一出力の連続値、0/1二値 | 多クラス、順序分類、任意の同時事後分布 |
| 多出力・多目的 | 独立な2回帰の同時最大化、観測 Pareto と体積は目的ごとの方向指定に対応 | 相関多出力の学習、3目的以上、異方向の同時最適化 |
| 連続・混合・制約 | 連続 q=1〜4、整数1軸の混合は q=1、単目的改善の出力上限 | 一般のカテゴリ変数・非線形等式。操作ごとの組合せは[数理契約](numerical-contracts.md)を参照 |
| 能動学習・実験計画 | 標準偏差、積分分散、1軸の多忠実度 | 分類向け獲得関数、複数忠実度軸 |
| 時系列・物理 | ローター加速度、列単位の異常検知、線形積分器の MPC | 汎用時系列予測、実機操作、機能データ GP、信頼性計算 |
| 上記以外 | 上流に存在する場合の発見・設定・静的判定 | runtime_verified が false の構成の数値動作は未検証 |

### 開発計画 §10 の代表シナリオ

1. test_material_restart で合成2変数の GP、入力制約付き Study の候補、合成損失、CLI 再起動後の tell、最良値履歴と元の学習版による予測面を確認する。Study に取り込むのは観測履歴。
2. test_plot_values と test_native_optimizations で異方向の2目的、制約による除外、固定参照点での累積体積、2目的最大化の候補を検査する。
3. test_regression_operations と第6章で学習版を再利用し、等重みの入力点、UQ と局所感度を結果報告に保存する。
4. test_twin_workflow、test_sensor、test_monitoring、test_simulation で振動、異常判定、独立した MPC を検査する。
5. test_preview_contract は隔離したテストアプリで将来の入出力スキーマを登録し、計算の受付を拒否することを検証する。実計算4項目と契約試験1項目を区別する。

### マイルストーンと証拠

| Phase | マージ済み SHA | 主な試験・成果物 |
|---|---|---|
| 01〜02 | 50ce13a、7941507 | test_health、test_foundation |
| 03〜04 | d316c83、3848eb8 | test_catalog、test_configuration、audit_stage0.py |
| 05〜06 | 7e8cf07、7677d1a | test_resources、test_models |
| 07〜08 | 13ef50f、df7138c | test_optimizations、test_studies |
| 09〜11 | 4a2bb8f、26b0315、c6d43a7 | test_queue、test_model_lifecycle、test_visualization |
| 12〜13 | 29996dd、878e0e6 | test_operations、test_workflows、examples/workflow.py |
| 14 | d12bfde | test_hardening、[導入・復旧](operations.md) |
| 15 | 18e8127 | test_release、[OpenAPI](openapi.json)、[測定結果](performance.md)、[リリース判定](release.md) |

Phase 01〜15 はマージ済み。Phase 15 の [候補ブランチの CI](https://github.com/tanakakao/robotorchan-api/actions/runs/52194446663) は全9件成功。技術判定と公開は別に扱う。公開にはライセンスと配布条件の確認および承認が必要。性能の暫定目標のうち予測時間と追加 RSS は未達。

Linux Python 3.12.14 の基本環境は pytest 29件成功、依存条件による10件スキップ。固定版本体と3拡張を導入した環境は39件成功、スキップなし。警告3件は BoTorch の観測値の標準化・入力範囲と、REFPROP 未設定時の CCP による HEOS 選択。実 HTTP の全8章、Ruff、wheel ビルド、別の仮想環境への導入と pip check、起動とプロジェクト登録を確認した。Phase 14 の wheel と OpenAPI を照合し、版番号以外は一致した。

## Phase 01

Phase 01 の記録。[完了基準](phase-completion-criteria.md) の Phase 01 を達成（1/15）。[PR #1](https://github.com/tanakakao/robotorchan-api/pull/1) の実装 5d8b5e1 は [CI](https://github.com/tanakakao/robotorchan-api/actions/runs/51975522886) で Ubuntu・Windows × Python 3.11～3.13 の 6/6 が成功。数値ライブラリはこの行列に含まない。API の main は 6f84a5b、開始時の PR と Actions 実行履歴は空。

## Stage 0 監査

[固定版](architecture.md) の scripts/audit_stage0.py による configuration_coverage の集計。各行の unverified、import_unavailable、configuration_only は 0。

| kind | 識別子 | direct | alias_only | base_class_only |
|---|---:|---:|---:|---:|
| model |395|279|114|2|
| acquisition |124|114|10|0|
| optimizer |36|36|0|0|
| search_strategy |14|14|0|0|
| model_proposal |2|2|0|0|
| 合計 |571|445|124|2|

Phase 01 時点で HTTP カタログ 0/571、上記 direct の schema 公開 0/445。native では 1/445 の構築を検証。HTTP 数値実行・永続化・数値 workflow は未提供で、対象操作・保存型・ケースの分母は未確定。health の E2E は 1/1。

## 実行証拠

Debian 13、Python 3.12.14。README の Ruff 2 コマンド、pytest 5/5（test_openapi_and_host_policy、test_invalid_bind 3例、test_cli_health）、wheel ビルド、新規 venv で wheel と dev extra をインストール後の pip check と pytest 5/5 が成功。別環境で上流の固定コミットからビルドし、pip check と監査スクリプトも成功。

開発計画 §14 の上流 Git 以外の公式サイト7件は接続時 403。公式資料の版別照合は保留。この時点での数値機能の範囲は Phase 02 でも同じ。

## Phase 02

main 50ce13a から開始。CLI、Settings、lifespan、SQLite v1、readyz、認証付き info、エラーと要求 ID、ローカル Swagger UI を実装。Linux Python 3.12 で Ruff と pytest 7/7 成功。Chromium で Swagger UI から readyz を実行し 200 を確認。CI は PR の最新結果を参照。worker と数値 adapter は未導入。

## Phase 03

main 7941507 から開始。上流 main は ADR 001 と同じ 10cd0a796b4585e8de81405e16e70f77b3d5be48。Discovery 5種類の 571/571（direct 445、別名124、基底クラス2）と設定専用33種類の80件を合わせ、一覧・詳細は651件。設定定義の対象は445 + 80 = 525件。別名は重複計上しない。数値実行は未提供で全件 runtime_verified=false。永続化・workflow の対象は未確定。

Linux Python 3.12 で基本環境の pytest 8/8。実 CLI の認証付き HTTP で model 395件を取得し、binary.alebo の schema が ALEBOBinarySingleTaskGPClassifier を示すことを確認。全件検証は tests/test_catalog.py と CI の catalog ジョブを参照。

## Phase 04

API main d316c83 から開始。上流 main f1a67f84cb88b1fd71f3251fa2a83ab229c4ed9b の configuration、discovery、workflow に固定版との差分なし。検証対象は引き続き ADR 001 の 10cd0a7。Phase 03 の識別子と schema の分母に変更なし。

Linux Python 3.12 の基本環境で pytest 9/9。固定版 CPU で tests/test_configuration.py が成功し、Conditional・Incompatible・Unknown の3例で判定と推薦を上流と比較。Chromium の Swagger UI で認証後、カタログ、設定検証、互換性判定、推薦の4/4が HTTP 200。実データ照合と学習・最適化は未提供。CI 結果は Phase 04 PR を参照。

## Phase 05

main 3848eb8 から開始。SQLite v2、プロジェクトの競合検出、データセット版と CSV 成果物、プロジェクトを指定した参照照合を追加。Linux Python 3.12 で pytest 15/15、Ruff、wheel ビルド、pip check が成功。実 CLI の HTTP 経由で作成、登録、プレビュー、再起動後の原本取得、シンボリックリンクへの差し替え拒否を確認した。CI の固定版ジョブでは設定検証とデータセットを統合して照合する。

対応形式は UTF-8 CSV のみ。保存・復元確認は CSV 1/1 形式。任意ファイルや学習済みモデルは含まない。数値実行・モデル保存の分母と Phase 03 のカタログ対象は変更なし。次は Phase 06 のモデル構築・学習・予測。

## Phase 06

main 7e8cf07 から開始。調査時の上流 main d7047ba88b6f5aab25525fc06ad0d6c9c2c16cb5 に対して configuration と対象の標準回帰・二値分類モジュールを比較。実行と復元には requirements-catalog.txt の 10cd0a796b4585e8de81405e16e70f77b3d5be48 を使用。

| 指標 | 範囲と証拠 |
|---|---|
| Catalog / descriptor | Phase 03 の 651 識別子と 525 設定を維持 |
| Runtime | 対象 2/2 型。Discovery の直接設定可能な model 全体では 2/279。SingleTaskGP と BinarySingleTaskGPClassifier の構築・fit・予測 |
| Persistence | 2/2 型で一度 CLI を停止し同じ保存先から復元。元の CSV と同じ環境が必要 |
| E2E | 2/2 経路。8行、seed 17、未学習点 0.15 と 0.65。tests/test_models.py で回帰の平均と分散（観測ノイズ有無）、分類の2列の確率を直接実行と照合 |

Linux Python 3.12 の基本環境で pytest 16/16、Ruff、wheel ビルド、pip check が成功。固定版で独立プロセス試験が成功。二値分類では 0/1 ラベルに対し上流の InputDataWarning が発生する。ラベルは変換しない。取消と再起動による中断の試験は SQLite に投入した待機行で状態を確認する。ネイティブ処理の即時停止やクラッシュ後のワーカー再生成は未対応。CI の最新状況は PR を参照。

後続の多出力、多クラス、混合変数、制約、時系列、BO・AL 等の実行は未提供。ジョブ制御の本格化は Phase 09、モデルの削除・移行や成果物管理の拡張は Phase 10 で扱う。

## Phase 07

API main 7677d1a から開始。上流 main 82d2f0a3fb6b7671a832f45781910e897ba91f55 の configuration には FunctionalKernel が追加された。今回の獲得関数・optimizer の実装に変更はなく、Phase 06 の保存済みモデルと互換な固定版 10cd0a796b4585e8de81405e16e70f77b3d5be48 を維持した。

| 指標 | 検証範囲 |
|---|---|
| カタログ・設定 | 固定版の651識別子と525スキーマを維持 |
| 実行 | 直接設定可能な model 3/279、acquisition 5/114、optimizer 1/36。別名や上流の全機能を実行済みとは数えない |
| モデル状態 | Phase 06 の2型に SingleTaskMultiFidelityGP を追加。専用モデルも学習後に保存・復元して候補を生成 |
| 候補生成 | 7/7 ケース。入力制約付き2点最小化、出力制約付き最大化、2目的最大化、連続と整数混合の能動学習、2点実験計画、多忠実度 |

Linux CPU、Python 3.12、8観測、学習 seed 17、候補 seed 0。独立 CLI のテストで候補の再評価と単目的の native 比較は rtol=1e-5、atol=1e-7。最適化時の内部バッチ処理による丸めを許容し、座標の完全一致は要求しない。能動学習は予測分散の平方根と比較した。再起動後に保存済み候補を再取得できた。ローカル予備試験の多目的計算では C++ 拡張キャッシュが書き込み不可で BoTorch の Python 実装が使用された。

基本環境では pytest 17件成功、固定版を要する1件はスキップ。固定版の Phase 07 試験は2/2成功。未対応の組合せは数理契約を参照。Study の観測登録・履歴管理は Phase 08 で扱う。

## Phase 08

API main 13ef50f から開始。上流 main 02e60ad3f714ac65dbd77b13cc73ea1f1d592615 と固定版 10cd0a796b4585e8de81405e16e70f77b3d5be48 の Study・履歴 API を照合し、固定版を維持した。

- 計画 §6 の Study 操作4件（作成、ask、tell、履歴）に一覧と詳細取得を追加。SQLite v5 に設定、試行、再送情報を保存する。
- カタログ651識別子、設定525スキーマを維持。HTTP 実行範囲は model 3/279、acquisition 5/114、optimizer 2/36。sobol は Study 内でのみ使用する。
- tests/test_studies.py は 2次元・線形入力制約付き最小化で、二重 ask、並行 tell、再送、未評価と観測済みの2段階での再起動、GP 提案と失敗登録を扱う。履歴復元対象は連続・単目的の1型。重みや乱数状態の完全再開は対象外。
- M2 の通し試験は tests/test_models.py で1次元の8観測から学習と予測を行い、同じ版の観測を Study に取り込み、次の条件と測定値を登録する。Phase 09 でジョブ制御を拡張する。

Linux Python 3.12 の基本環境で pytest 18件成功、数値環境用1件スキップ。Ruff、wheel ビルド、pip check が成功。固定版 CPU の Study・モデル統合試験は 2/2 成功。二値ラベルに関する上流の InputDataWarning を確認。各 OS の結果は PR の CI を参照。

## Phase 09

API main df7138c から開始。上流 main は 8a9942442346bf8f1d8fe56a96780a6c0cc56c32。今回の変更は API のジョブ管理に限定し、数値本体は検証済みの 10cd0a796b4585e8de81405e16e70f77b3d5be48 を継続利用する。カタログ651識別子、設定525スキーマ、HTTP 数値実行範囲（model 3/279、acquisition 5/114、optimizer 2/36）は Phase 08 と同じ。

非同期3操作中3件（fit、optimize、ask）を SQLite v6 の共通キューへ接続。1件ずつ spawn し、生存確認・取消・異常終了・時間上限を監視する。自動再試行なし。再起動時は待機中の初回実行を継続し、実行途中は中断する。同期予測と獲得値評価は別枠。複数サーバー、途中状態の再開、数値進捗の推定は対象外。

Linux Python 3.12 の基本環境で pytest 19件成功、固定版用2件スキップ。Ruff、wheel ビルド、pip check が成功。tests/test_queue.py の固定版 CPU 試験は2/2成功。4並列取得で1件だけ取得し、実際の子プロセスの異常終了、次の処理の成功、取消、時間超過、別 CLI 起動時の取得を確認した。Phase 08 の storage.py で作成した v5 DB からの手動移行試験で queued の再取得、running の中断、cancelled の保持を確認。Windows と Ubuntu の結果は PR の CI を参照。

## Phase 10

API main 4a2bb8f から開始。上流 main 7d72f3b861051477e174640cd9ccb0807a5f8591 を確認し、復元互換性のため固定版 10cd0a796b4585e8de81405e16e70f77b3d5be48 を継続使用。公開 configuration_digest と environment_provenance を利用する。カタログ651識別子、設定525スキーマ、HTTP 数値実行範囲（model 3/279、acquisition 5/114、optimizer 2/36）は維持。

- 永続化の対象は API で学習可能な3型中3型。保存時の再構築検査に加えて tests/test_models.py と tests/test_optimizations.py で再起動後の予測を比較する。
- 保存対象の4操作（fit、optimize、ask、tell）に対して成功時に入力、出力、環境を同時確定。モデル ZIP、実験 JSON の出力、未使用モデル登録の削除と参照保護を追加。
- Linux Python 3.12 の基本環境で pytest 20件成功、固定版用2件スキップ。Ruff、wheel ビルド、pip check 成功。Phase 09 の CLI で SingleTaskGP を学習した SQLite v6 を v7 に移行し、同じ入力で平均・分散の一致と旧実験の runtime が null になることを実 HTTP で確認。各 OS の固定版試験は PR の CI を参照。

外部 ZIP の取り込み、実験履歴の一括削除、参照中の版の削除は提供しない。Phase 11 で可視化用のデータ API を扱う。

## Phase 11

API main 26b0315 から開始。上流 main 87ebb29f56a85d0b1705f1bfead52856ccc0efb3 と固定版 10cd0a796b4585e8de81405e16e70f77b3d5be48 の visualization 配下に差分はなく、既存の保存済みモデルに対応する固定版を使用。カタログ651識別子、設定525スキーマ、数値実行の model 3/279、acquisition 5/114、optimizer 2/36 を維持。

計画 §9 の可視化7項目（予測曲線、予測面、獲得関数、parity、Study 履歴、Pareto、分類確率）を3ルートで提供する。獲得値の可視化は実行対応5種中2種で、単一モデルの q=1 に限定。Pareto は観測済みの2目的、任意の上限制約1列と固定参照点のハイパーボリュームに対応。画像の描画や外部レンダラーは含まない。

Linux Python 3.12 の基本環境で pytest 21件成功、固定版用3件スキップ。Ruff、wheel ビルド、pip check が成功。固定版の実 HTTP 試験では独立に学習した GP と平均・区間を比較（rtol=1e-5、atol=1e-7）。学習列と表示軸の順序を逆にした面、確率と獲得値、制約付き前線と累積体積、再起動後の Study の試行番号と最良値を検証。両 OS の結果は PR の CI を参照。

M3 の範囲は Phase 09 の永続ジョブ、Phase 10 の版付き成果物、Phase 11 の読み取り専用可視化データ。Phase 12 では拡張操作を扱う。

## Phase 12

API main c6d43a7 から開始。上流 main e7c31d956ed043018f30219f84cc8cda07d0d0ad を確認し、本体は固定版 10cd0a796b4585e8de81405e16e70f77b3d5be48 を維持。独立した3拡張のコミットは requirements-extensions.txt に記載。カタログ651識別子、設定525スキーマ、数値実行の model 3/279、acquisition 5/114、optimizer 2/36 は変更なし。

計画の4領域中4領域で代表操作5件を実行。学習済み SingleTaskGP の不確実性伝播と局所感度、MAD による異常検知、ローターの加速度計測、線形 MPC の閉ループシミュレーションに対応。reliability は将来用の契約のみで実行対象外。実機制御は扱わない。

Linux Python 3.12 の基本環境で23件成功、依存条件により7件スキップ。固定版本体と3拡張の環境で foundation、operations、queue の10件成功。実 HTTP 経由で独立学習した GP の結果、異常判定と p 値、加速度32点、MPC の解析解を照合した。SQLite v7 から v8 への移行でジョブ順序とキャンセル時の終了記録を確認。Ruff、wheel ビルド、pip check が成功。両 OS の検証結果は PR の CI を参照。

## Phase 13

API main 29996dd から開始。上流 main e7c31d956ed043018f30219f84cc8cda07d0d0ad と本体固定版 10cd0a796b4585e8de81405e16e70f77b3d5be48 を確認。Phase 12 の数値処理を再利用し、カタログ651識別子、設定525スキーマ、実行 model 3/279、acquisition 5/114、optimizer 2/36、拡張代表操作5件を維持。

計画 §9 のワークフロー2経路中2件を Linux Python 3.12 の実 HTTP で確認。SingleTaskGP の学習版から UQ、3つの Twin の CSV 版から MAD へ接続した。固定 DAG のノードは4種。任意コード、ループ、並列計算、実機接続は扱わない。Python クライアントの対象はこの2経路の準備・実行・結果取得。M4 の対象は Phase 12 と13。

基本環境は24件成功、依存条件で9件スキップ。固定版と拡張の workflows・queue・operations は11件成功。CCP の REFPROP 未設定による HEOS 選択と BoTorch の入力範囲の警告が各1件。サンプルの CLI 実行、OpenAPI の経路、v8 から v9 への既存プロジェクト保持と外部キー検査、Ruff、pip check、wheel ビルドを確認。両 OS の CI 結果は PR を参照。独立拡張 CI は Ubuntu のみ。

## Phase 14

API main 878e0e6 から開始。Phase 13 の実行範囲と固定版本体 10cd0a796b4585e8de81405e16e70f77b3d5be48 を維持。脅威モデルと受信条件を更新し、ローカル排他、停止中の backup、移行・復旧手順、ハッシュ付きの基本実行用とビルド試験用ロックを追加した。SQLite は v9 のまま。ライセンス確認とリリース承認は別途必要。

Linux Python 3.12 の基本環境で28件成功、数値依存による9件スキップ。固定版本体・拡張ありで workflows と queue の5件成功。計画の2経路中2件を再実行し、保存分からの版指定予測、ワークフロー結果の一致、未完了ジョブがある場合の保存拒否、v8 からの移行時の待機ジョブ保持を検査した。Ruff、wheel ビルド、別環境への導入、pip check、OpenAPI 生成成功。両 OS の結果は PR の CI を参照。数値依存の全推移ハッシュ固定、ネットワーク共有、総ディスク使用量の制限は対象外。

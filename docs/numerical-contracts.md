# Stage 0 公開契約

固定版と再実行方法は [ADR 001](architecture.md) を参照。以下は上流の契約。HTTP 経由の数値操作は Phase 06 の範囲に限る。

| モジュール | 監査した入口 | API 統合時の扱い |
|---|---|---|
| configuration | list_configuration_kinds(), list_configurable_components(kind), configuration_schema(kind, name, /), validate_config(config), build_component(config, *, references=None, initial_trials=()) | version 1 の kind/type/params を維持。構築時に暗黙の fit を追加しない |
| discovery | list_components(kind), describe_component(kind, name, /), configuration_coverage(kind, /), configuration_parameter_audit(kind, name, /) | 別名、基底クラス、未検証、import 不可を区別。引数対応と識別子対応を分ける |
| reproducibility | configuration_digest(config), environment_provenance(), save_configuration(path, config), load_configuration(path), restore_study | 設定と履歴の復元は学習済み状態、乱数、optimizer の完全復元を保証しない |
| workflow | ProblemSpec, check_compatibility(spec, *, model, acquisition, optimizer=None, search_strategy=None), recommend_compatible_workflows | 条件と理由を保持。互換判定は精度を保証しない |

数値リテラルは CPU float64、分類ラベルは int64。参照はサーバー検証済みオブジェクトに限定し dtype/device を維持する。監査例は入力 (3,1)、出力 (3,1)、SingleTaskGP の内部 train_targets (3,) を確認する。q=1 の qLogExpectedImprovement は posterior と構築引数の確認が必要な conditional。学習・予測・最適化は未検証。

## Phase 04 静的判定

validate_config と reference_names を使用し、configuration_digest は正式名に変換した descriptor の順序を含めて計算する。bindings や実データは digest に含まない。problem の型は上流 problem/ProblemSpec descriptor で検査し、ProblemSpec の初期化で意味的制約も検査する。check_compatibility の compatible、conditional、incompatible、unknown と理由を保持する。recommend は上流順で返し、性能順位や実行成功を保証しない。

## Phase 05 表データ

UTF-8（BOM 可）の矩形 CSV を扱う。先頭行は一意な列名、データは1行以上。空欄・空白のみ・NUL・数値列の NaN と無限大・int64 範囲外は拒否する。文字列は数値に変換しない。shape は [行数, 列数]。単位変換・正規化・欠損補完は行わない。SHA-256 は元バイト列が対象。JSON の大きな int64 の精度はクライアントにも依存するため原本は export から取得する。

## Phase 06 数値実行

1つの保存済み CSV 版から、順序付き input 列（1～16列）と target 1列を選ぶ。4～512行が既定。欠損・文字列・重複列・絶対値が 2^53 を超える整数は拒否。入力 X は CPU float64 の [n,d]、Y は [n,1]。独自の正規化や単位変換は加えない。予測点 [m,d] は元の入力と同じ単位で指定する。

| 型 | 学習と出力 |
|---|---|
| SingleTaskGP | float64 目的値、上流既定の変換・尤度で exact MLL の fit（最適化1回あたり maxiter 100）。posterior の周辺平均と周辺分散は各 [m,1]。平均は元単位、分散はその二乗。既定は潜在関数、observation_noise=true で観測ノイズを含む |
| BinarySingleTaskGPClassifier | 0 と 1 の両方を含む int64 ラベル。native fit の変分 ELBO、Adam、60 epochs。predict_proba の [m,2] は順に P(0)、P(1)。0/1 は標準化せず、入力に関する上流警告を保持 |

成功は native fit の正常終了、有限な学習パラメータ・出力、復元試験の合格を示す。収束や精度は保証しない。警告はカテゴリ名で返す。学習先頭最大8点の保存前後と独立試験の未学習2点で rtol=1e-6、atol=1e-8 を使用。CPU 数値演算の丸めとゼロ近傍を許容しつつ、変換や列順の違いを検出するための基準。全共分散・多出力・多クラス・固定ノイズ指定・独自 transform・GPU は範囲外。

## Phase 07 獲得関数・実験計画

上流の configuration.build_component と optim.optimize_acqf の botorch バックエンドを使用する。候補は入力の元座標、CPU float64。常に獲得関数を最大化し、結果は q 点の組に対するスカラー1個。値の単位や符号を種類間で揃えない。初期化・サンプリングの seed を保存し、最適化は maxiter=64。大域最適性や同一点の再現は保証しない。

- 単目的は qLogExpectedImprovement。最小化なら LinearMCObjective の重みと best_f の両方を反転する。出力制約は独立な2つの GP を ModelListGP にまとめ、第2出力 ≤ upper を BoTorch の outcome constraint として扱う。制約は事後サンプルに作用し、実際の測定が必ず条件を満たす保証はない。
- 多目的は独立2出力。第1・第2の順で同じ行の観測を組み合わせ、FastNondominatedPartitioning と qLogExpectedHypervolumeImprovement を使用。参照点は各目的に対して望ましくない側の値を利用者が指定する。両 log 改善量は SobolQMCNormalSampler の64サンプルで評価する。
- 能動学習では回帰の潜在標準偏差を最大化。実験計画では qNegIntegratedPosteriorVariance で仮観測後の積分分散の負値を最大化する。mc_points は候補集合ではなく積分点。
- 入力制約は各点で coefficients と x の内積 ≥ rhs。狭義の実行可能点が存在する範囲を要求し、解の再検査の許容誤差は 1e-6。整数混合は連続 GP の探索座標を整数に制限し、上流の列挙・連続最適化を利用する。カテゴリ専用カーネルや丸め処理は使用しない。
- 多忠実度では登録時に type=SingleTaskMultiFidelityGP、最後の input 列を正規化済みデータ忠実度にする。少なくとも1つの設計変数と、1 を含む [0,1] の異なる2水準以上が必要。目標忠実度は 1、探索時の上限も 1。project_to_target_fidelity、AffineFidelityCostModel（fixed_cost + fidelity_weight × 忠実度）、InverseCostWeightedUtility を使う。candidate_set も忠実度列を含む。次の観測候補は低忠実度でもよい。

分類用獲得関数、3目的以上、目的ごとに異なる方向、複数不等式・等式・非線形入力制約、カテゴリ変数、複数忠実度軸、任意 callable の受け付けは未対応。

## 単目的 Study

連続変数のスカラー観測を扱う。入力制約は変数名を bounds 順に索引化し、係数と入力の内積 ≥ rhs を CandidateConstraints に渡す。候補生成は固定版 Study.ask に委譲する。初期探索後は SingleTaskGP、qLogExpectedImprovement、sobol（raw_samples=128）を使う。tell は元の目的値を受け取り、方向は Study に指定する。外部の観測履歴は add_trial、start_trial、tell の順に登録する。出力制約、多目的、非同期バッチ、時間付き観測には対応しない。

restoration は history_only。descriptor と configuration_digest は基本 seed に対応する。新しい Study で初期乱数列を毎回先頭から繰り返さないよう、提案ごとに（基本 seed + 取込行・失敗を含む既存試行数）mod 2³¹ を Study、sobol、ワーカーの Torch に適用する。候補の一意性や連続稼働する native Study との乱数列一致は保証しない。履歴から必要時に再学習し、モデルの重み、optimizer、乱数生成器の内部状態は引き継がない。

## Phase 10 復元検査

永続化対象は SingleTaskGP、BinarySingleTaskGPClassifier、SingleTaskMultiFidelityGP の3型。設定カタログ上の他の型について学習状態の永続化は提供しない。学習時に同じ入力で再構築し、変換・尤度を含む state_dict の全キー、各テンソルの dtype と shape を照合し strict=True で読み込む。保存直前と復元後で先頭最大8点の平均・分散またはクラス確率を比較し、rtol=1e-6、atol=1e-8 を満たした場合だけ公開する。

予測・最適化時は、所有先、学習ジョブ、モデル版、列順、データ版、保存時の設定・メタデータ、NPZ のサイズ・SHA-256 を確認する。学習版 CSV のハッシュ、公開 configuration_digest と固定版依存環境を照合してから状態を復元する。実験記録には公開 environment_provenance の Python・OS・アーキテクチャ・依存版と、本体 SHA、API 版を記録する。OS 等は監査情報で、別環境での数値の完全一致は保証しない。

## Phase 11 グラフの意味

robotorchan.visualization の公開 make_slice_grid と prepare_* を使用する。学習データの列順で固定値を割り当て、入力・出力とも元の座標系で示す。prepare_posterior_data の帯はガウス過程の各点の95%周辺区間であり、曲線全体の同時被覆を保証しない。既定は潜在値で、observation_noise=true で観測ノイズを含める。prepare_prediction_surface_data の平均・標準偏差は目的列と同じ単位、分散はその二乗。prepare_regression_predictions と prepare_predicted_vs_actual_data は訓練点での適合を示す。未知データへの予測性能の評価には別の検証が必要。

prepare_class_probability_data と prepare_decision_boundary_data には二値分類モデルを渡す。確率は無次元。prepare_acquisition_data と prepare_acquisition_surface_data には Phase 07 と同じ構築関数を使用し、対数 EI は対数スケールのまま返す。標準偏差は目的列と同じ単位。複数候補の同時獲得値は従来の evaluate で取得する。

prepare_pareto_front_data は実行可能な観測の支配関係を指定方向で判定し、元の目的値を表示する。prepare_hypervolume_data は同一の実行可能性と固定参照点を使う。単位は目的2列の単位の積。prepare_study_history_data は公開試行履歴から復元した Study を使用する。探索の進行、再学習、候補の確定は行わない。

## Phase 12 操作契約 v1

- uq.propagate は復元した SingleTaskGP と1〜128個の等重みの入力シナリオを robotorchan.uq.propagate_uncertainty に渡す。潜在事後分散を含む。variance は条件付き平均の母分散 input_variance と条件付き分散の平均 conditional_variance の和。観測ノイズは含めない。
- sensitivity.local は同じモデルの事後平均に robotorchan.sensitivity.local_sensitivity の自動微分を適用する。出力は [点数, 入力数]。元の目的単位を各入力単位で割った尺度になる。
- anomaly.mad は3個の異なるデータセットと異なる原本ハッシュが必要。正常学習行で MADDetector を fit し、別の正常校正行のスコアで RankCalibrator を fit する。評価行に detect を適用し normal、alert、abstain と理由を保持する。入力列の名前・型・単位を一致させる。任意の正の scale_floor は特徴量の単位で指定する。全列が定数で有限スコアが得られない場合などは失敗となる。標本の独立性と正常性は利用者が確認する。
- twin.rotor は create_equipment の既定ロータ、節点2の x 方向の調和力、節点0の x 加速度センサーを使用する。一定回転数で time_response を計算し measure にノイズの標準偏差と seed を渡す。time_s は0から始まり間隔は 1/sampling_rate_hz 秒。加振周波数は Nyquist 周波数未満。noise_std の単位は m/s²。
- mpc.simulate は1秒刻みの LinearDynamics（A=B=1）、ゼロ参照、Q=R=P=1、状態範囲 [-10,10] と対称入力上限を使用する。各時刻に LinearMPC.solve が返す実行可能な先頭 action のみで LinearPlant.step を進める。action が得られない場合は失敗。外部機器や外部シミュレータへの接続はない。

## Phase 13 ノード間の数値契約

学習ノードは登録済み SingleTaskGP の入力順・学習データ版を固定し、当該ジョブが生成した学習版を UQ に渡す。シナリオ点の各行の幅はモデル入力次元に一致させる。平均と分散は Phase 12 の等重みの定義に従う。Twin から MAD へは加速度列 acceleration（float64、m/s²）をそのまま渡す。時刻列を特徴に含めず、リサンプリングや単位換算をしない。3つの CSV は異なるチェックサムを要求する。正常な校正条件の選択と独立性の判断は利用者が行う。

## Phase 15 検証環境

[全8章](guide.md) の参照出力は Linux CPU での合成例。第2〜6・8章は学習 seed 17。Study の提案用 seed は履歴長も反映する。最適化候補は値の完全一致を要求せず、制約充足と同じ獲得関数での再評価を検査する。性能測定には別の seed 0 の格子を用いる。[実測条件と許容誤差](performance.md) を参照。

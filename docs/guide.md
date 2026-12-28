# 実験データから候補提案まで

## Notebook の準備

[README](../README.md) の仮想環境と固定版 CPU の手順を使う。Python 3.12 で、以下をリポジトリ直下から実行する。第7章だけは MPC の追加依存が必要。第1章は数値ライブラリなしでも動く。

```sh
python -m pip install ".[client]" -r requirements-notebooks.txt
python -m pip install torch==2.10.0+cpu --index-url https://download.pytorch.org/whl/cpu
python -m pip install -r requirements-catalog.txt -r requirements-extensions.txt
python -m pip check
python scripts/run_notebooks.py
```

自動実行は一時ディレクトリで CLI を起動し、各章を独立した Python カーネルで最初から実行する。既存の出力は検証に使わない。個別実行は例として `python scripts/run_notebooks.py 2 3`。処理後に一時データは消える。手動で使う場合は先に `robotorchan-api serve` を起動する。同じ仮想環境を選んだ Jupyter 対応エディターで notebooks を作業ディレクトリとして開き、指示に従って CLI に表示された**ファイルのパス**を入力する。既定ポートは8000。別ポートを使う場合はカーネルの環境変数 ROBOTORCHAN_PORT に設定する。手動実行分のプロジェクトは保存される。

| 章 | 何を確かめるか |
|---|---|
| [01 Quickstart](../notebooks/01_Quickstart.ipynb) | 認証、配布版、利用可能なアダプターとプロジェクト版 |
| [02 GP](../notebooks/02_GP.ipynb) | 列定義、回帰と二値分類の選択、予測と復元、多忠実度用の設定例 |
| [03 BO](../notebooks/03_BO.ipynb) | 入力不等式を満たす候補と獲得値の再評価 |
| [04 AL](../notebooks/04_AL.ipynb) | 標準偏差を基準にした探索 |
| [05 Study](../notebooks/05_Study.ipynb) | 既存観測からの ask、合成実験、tell、最良値の推移 |
| [06 UQ](../notebooks/06_UQ.ipynb) | 等重みのシナリオ、分散の分解と感度 |
| [07 Extensions](../notebooks/07_Extensions.ipynb) | 閉ループ MPC と保存結果の再取得 |
| [08 Workflow](../notebooks/08_Workflow.ipynb) | 学習版を下流の UQ に引き渡す固定 DAG |

第2章末尾の「セルで定義した配列から学習する」では、Jupyter 上で入力と目的値を定義し、手元に CSV ファイルを用意せず学習・予測できます。

## 手元の CSV で試す

[第2章](../notebooks/02_GP.ipynb) はデータの指定から予測までを単独で実行できる。まず同梱のデータで結果を確かめ、手順1の設定セルだけを変更して再実行する。

| 例 | 入力列 | 予測したい結果 | 選ぶモデル |
|---|---|---|---|
| [配合試験](../notebooks/data/formulations.csv) | x、z | 損失 y の平均と標準偏差 | SingleTaskGP |
| 同じ配合試験 | x、z | passed が 1 になる確率 | BinarySingleTaskGPClassifier |
| [乾燥工程](../notebooks/data/drying.csv) | temperature、minutes | 強度 strength | SingleTaskGP |
| [簡易計算と詳細計算](../notebooks/data/drying_fidelity.csv) | temperature、minutes、fidelity の順 | 指定した忠実度での強度 | SingleTaskMultiFidelityGP |

1. `csv_path` に UTF-8 の CSV を指定する。相対パスの基点は notebooks ディレクトリ。合成例の設定をコピーする場合は、第2章末尾の乾燥工程用のコードを使う。
2. `columns` にファイルの全列をヘッダー順で指定する。試料 ID は metadata、実験条件は input、測定結果は target。文字列には string、二値ラベルには int64 を指定する。
3. `inputs` に実際に使う入力列、`tasks` にモデル名と目的列、`conditions` に予測したい条件を指定する。合否のないデータでは分類の行を削除する。入力単位は学習時とそろえる。
4. 手順2で列順と行数を確認してから送信する。手順3以降はローカルの保存先にデータが残る。共有前にはプレビューや予測結果に実データが含まれていないか確認する。

各章は新しいプロジェクトを作る。第2章の設定は後続章に引き継がれない。第3〜6・8章でも冒頭の CSV と列定義を変更し、探索範囲、制約、予測点を新しい入力列の順序と単位に合わせる。第5章の合成実験を実データに置き換える場合は、提案した条件で測定してから tell に進む。

## 数理的な読み方

[上流 GP 解説](https://github.com/tanakakao/robotorchan/blob/10cd0a796b4585e8de81405e16e70f77b3d5be48/docs/theory/02_gaussian_process.md) の事後分布を、API では点ごとの平均と周辺分散として読む。予測入力の各行は1条件で、列順は登録時の inputs に従う。観測ノイズを含めるかは observation_noise で選ぶ。点間の相関が必要な計算を周辺分散だけで再現することはできない。二値分類はラベル 0、1 の順の確率を返す。

[ベイズ最適化](https://github.com/tanakakao/robotorchan/blob/10cd0a796b4585e8de81405e16e70f77b3d5be48/docs/theory/01_bayesian_optimization.md) では次の測定で得る改善を考える。第3章の合成損失では小さい値が望ましい。best_f は元の単位で渡し、最小化の符号変換を重ねない。q が2なら獲得値は2条件の集合に対する1値。第4章の[獲得関数](https://github.com/tanakakao/robotorchan/blob/10cd0a796b4585e8de81405e16e70f77b3d5be48/docs/theory/04_acquisition_function.md)は未観測領域の不確かさを重視する。実験結果を登録するなら Study の ask が発行した trial_id を使う。単独の最適化ジョブには tell できない。

[不確実性伝播](https://github.com/tanakakao/robotorchan/blob/10cd0a796b4585e8de81405e16e70f77b3d5be48/docs/theory/34_uncertainty_quantification.md) の第6章では離散シナリオを等確率とする。全分散はシナリオ間の予測平均の分散と、各点の条件付き分散の平均の和。入力の変動を抑える効果と、追加測定によるモデルの改善余地を区別する。[局所感度](https://github.com/tanakakao/robotorchan/blob/10cd0a796b4585e8de81405e16e70f77b3d5be48/docs/theory/35_sensitivity_analysis.md) はその点での予測平均の勾配で、単位の違う列を絶対値だけで順位付けしない。

## 実装とデータの対応

[共通 HTTP 処理](../notebooks/local_api.py) でトークンを読み、合成 CSV と列定義を multipart で登録する。学習と最適化は HTTP 202 の後にジョブの終端状態を確認する。開発時には [型付きクライアントの例](../examples/workflow.py) も参照できる。

| 資源 | 再利用するときに固定するもの |
|---|---|
| Project / Dataset | 所属先とデータ ID、版、列順・役割・単位。更新時も元版を保持 |
| Model / Trained | 登録定義、元データの版、学習ジョブが返した学習版、依存環境 |
| Study / Trial | 現在の revision、保留試行 ID、観測履歴。再起動で学習途中の状態や乱数列までは戻らない |
| Job / Artifact | 受付 ID、終端状態、成果物 ID とハッシュ。失敗時に前の成功版を使用可能 |
| Workflow / Run | 定義 ID と版、ノードごとのジョブ ID、参照版。失敗した上流に依存するノードは skipped |

### API とアダプターの追加

1. 固定版の公開契約と [上流の構成判定](https://github.com/tanakakao/robotorchan/blob/10cd0a796b4585e8de81405e16e70f77b3d5be48/docs/capability_workflow.md) を確かめる。既存の構成記述、実行操作、表示専用の候補のどれに該当するか決める。
2. 新しい操作は operation_contracts.py に Strict の要求・結果型と入力制限を定義する。将来用の契約は operation_router の planned 引数で起動時に注入できる。test_preview_contract が最小例。これはスキーマの掲示専用でジョブを発行しない。
3. 実行する場合は PINS と REGISTRY、OperationId、Request と Result の型を更新する。operations.py で同一プロジェクト・版・列・寸法の確認、参照保持、実行分岐、結果の保存を追加する。operation_native.py で依存を遅延読み込みし、公開 API を呼ぶ。別形式の成果物には保存・復旧の検査も用意する。
4. 新しい経路が必要なら /api/v1 配下で FastAPI の DTO と応答コードを指定し、app.py で authorize を必須にする。計算はルーターから分離し、長時間処理は永続キューへ渡す。DAG で接続する場合は workflow_contracts.py と workflows.py に許可するポートと版解決を追加する。
5. 未導入・不整合・不正入力・取消・再起動を確認する。実 HTTP と独立した本体計算を比較してから実行対応表に加える。OpenAPI と [数理契約](numerical-contracts.md) も更新する。

## 困ったとき

| 症状 | 確認する箇所 |
|---|---|
| 401 / 403 | 最新の起動時トークン、Host と Origin の表記とポート。ブラウザーの別オリジンからは呼び出せない |
| 409 | 最新 revision、保留試行、同じキーでの異なる本文の再送、参照中の資源を確認 |
| 413 / 422 | ファイル容量と行・列上限、有限値、入力順、条件数、必須ポートを確認 |
| 429 / 503 | 待機枠、readyz、catalog/operations の依存状態、固定コミットと pip check を確認 |
| 起動できない | 同じ保存先を使うプロセス、.incomplete、DB 版を確認。[復旧手順](operations.md) に従う |
| 待機期限を超えた | ジョブ ID で状態を取得する。再送は同じキーを使い、不要な実行は明示的に取り消す |

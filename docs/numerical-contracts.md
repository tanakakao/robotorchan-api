# Stage 0 公開契約

固定版と再実行方法は [ADR 001](architecture.md) を参照。以下は上流の契約であり、HTTP 経由の数値操作は未提供。

| モジュール | 監査した入口 | API 統合時の扱い |
|---|---|---|
| configuration | list_configuration_kinds(), list_configurable_components(kind), configuration_schema(kind, name, /), validate_config(config), build_component(config, *, references=None, initial_trials=()) | version 1 の kind/type/params を維持。構築時に暗黙の fit を追加しない |
| discovery | list_components(kind), describe_component(kind, name, /), configuration_coverage(kind, /), configuration_parameter_audit(kind, name, /) | 別名、基底クラス、未検証、import 不可を区別。引数対応と識別子対応を分ける |
| reproducibility | configuration_digest(config), environment_provenance(), save_configuration(path, config), load_configuration(path), restore_study | 設定と履歴の復元は学習済み状態、乱数、optimizer の完全復元を保証しない |
| workflow | ProblemSpec, check_compatibility(spec, *, model, acquisition, optimizer=None, search_strategy=None), recommend_compatible_workflows | 条件と理由を保持。互換判定は精度を保証しない |

数値リテラルは CPU float64、分類ラベルは int64。参照はサーバー検証済みオブジェクトに限定し dtype/device を維持する。監査例は入力 (3,1)、出力 (3,1)、SingleTaskGP の内部 train_targets (3,) を確認する。q=1 の qLogExpectedImprovement は posterior と構築引数の確認が必要な conditional。学習・予測・最適化は未検証。

## Phase 04 静的判定

validate_config と reference_names を使用し、configuration_digest は正式名に変換した descriptor の順序を含めて計算する。bindings や実データは digest に含まない。problem の型は上流 problem/ProblemSpec descriptor で検査し、ProblemSpec の初期化で意味的制約も検査する。check_compatibility の compatible、conditional、incompatible、unknown と理由を保持する。recommend は上流順で返し、性能順位や実行成功を保証しない。

# 依存関係と採用理由

The table records the original benchmark dependency choices. Current
installations use the official Relay-BP 0.3.0 and Chromobius 1.1.1 wheels.
[Cluster handoff](cluster_reproduction/CLUSTER_HANDOFF.md#bootstrap-and-verify-the-paper-inputs)

環境は `environment.yml` と `requirements/benchmark-baseline.txt` に分ける。前者は Python 3.12 と数値計算・storage・開発用 toolchain の portable specification、後者は今回の decoder API と作図方式に対応する固定 version set とする。この基準 version set と integration test の実測結果は別に扱う。環境の解決、native build、adapter 検証、実描画の各結果を別途記録する。

## 1. 必須依存関係

| 依存関係 | 基準 | 使用目的と検証条件 |
| --- | --- | --- |
| Python | 3.12 | 一つの Conda 環境を親 agent が管理する。子 agent は install を変更しない。 |
| NumPy / SciPy | Conda で範囲指定 | bit/array 処理、sparse check matrix、exact binomial confidence interval。実解決 version を記録する。 |
| Stim | 1.16.0 | surface-code circuit、raw/decomposed DEM、detector sampling。回路と DEM の hash を保存する。 |
| Sinter | 1.16.0 | legacy compatibility と公式 rate-transform の比較。新 runtime の並列実行を Sinter に委譲しない。 |
| PyMatching | 2.4.0 | native matching、correlated decoding、選択された graph edge の抽出。original edge cost の契約を adapter test で確認する。 |
| Relay-BP | commit `5eb5b8fc61b2169066962ef90e4a6826024b5565` | F64 native detailed decode と metadata。ソース調査済みだが、本 kit 追加時点でこの Conda 環境へのビルド・結合検証は未実施。 |
| PyArrow | Conda で範囲指定 | columnar result storage、bounded row groups/segments。shot や chunk ごとの小 file を作る理由にはしない。 |
| PyYAML | Conda で範囲指定 | YAML の読み込み。読み込んだ値の schema/type/unknown-key validation は platform 側の責任。 |
| psutil / threadpoolctl | Conda で範囲指定 | RSS/resource 観測と対応する BLAS/OpenMP thread pool 制御。native allocation の厳密な上限や全 thread runtime の制御を保証しない。 |
| Matplotlib / rsmf | Conda の Matplotlib、rsmf 0.2.1 | 論文向け PDF と同一内容の PNG。rsmf が設定する PGF/TeX の実描画を必須検証とする。 |
| Rust / Cargo | Rust ≥1.92 | pinned Relay の source build。対象 platform の linker を含め実ビルドで確認する。 |
| pytest / Ruff / mypy / build | Conda で範囲指定 | meaningful contract tests、静的検証、distribution build。 |

現行 distribution の legacy 依存関係は段階的に整理する。`networkx` は環境に含め、`pygltflib` など残る依存関係は現在の `pyproject.toml` に従って統合担当が解決する。新 core の import が legacy optional dependency を不要に読み込まないよう、実装時に境界を確認する。

## 2. Native API の契約

Relay は platform が作る sparse `H` と original prior vector を `relay_bp.RelayDecoderF64` に渡す。`decode_detailed` / `decode_detailed_batch` の `decoding` から `estimated_obs_value` と prior LLR cost を計算し、`iterations` と `success` をそれぞれ `relay_bp.iterations`、`relay_bp.converged` に写す。`iterations` は実行された初期 BP と relay stages の合計、`success` は推定 error の syndrome consistency を表す。truth と一致したかどうかは observable mismatch から別に評価する。full posterior の出力を保存しない場合も、native detailed batch 自体がそれを確保するため、microbatch を制限する。

採用 commit は各 shot 開始時に設定 seed から RNG を再初期化する。この source-level 確認に加え、worker 数、shot 順序、microbatch を変えた adapter test で scientific output の一致を確認する。`logging=False` を基準とし、upstream の固定名 log file を並列 worker から生成しない。Relay `[stim]` extra は今回の matrix 入力経路に必要ない。

PyMatching の `xyz` では構築時と decode 時の双方で correlation を有効にし、`z_only` では双方で無効にする。correlated decode が返す reweighted objective を共通 `correction_weight` に流用しない。選択された graph edge に対し、correlation による reweighting 前の graph cost を合計する。PyMatching と Relay の prior cost はそれぞれの decoder representation に属し、同一の raw DEM mechanism error vector を復元した数値とは扱わない。

共通定義は、各 decoder representation の error vector と original priors に対する

\[
W(\hat e)=\sum_j \hat e_j\log\frac{1-p_j}{p_j}
\]

である。representation、parallel-edge merging、prior の由来を manifest に残す。必要な native output が得られることを、小さな既知例で確認してから本 smoke を実行する。

一次資料: [Relay decode result getters](https://github.com/trmue/relay/blob/5eb5b8fc61b2169066962ef90e4a6826024b5565/crates/relay_bp_py/src/decoder.rs)、[Relay stage loop / RNG](https://github.com/trmue/relay/blob/5eb5b8fc61b2169066962ef90e4a6826024b5565/crates/relay_bp/src/bp/relay.rs)、[PyMatching API source](https://github.com/oscarhiggott/PyMatching/blob/master/src/pymatching/matching.py)。

## 3. 追加しない依存関係と fork の条件

初期 runtime は stdlib の process primitives と明示的な bounded admission に基づき実装する。Ray、Dask、joblib を mandatory dependency にしない。joblib の automatic task batching は Relay の native memory 使用量や decoder microbatch を自動制御する機能ではない。threadpoolctl も任意の Rust thread pool を制御するものとして扱わない。これらの追加が必要になる場合は、解決すべき具体的な制約と既存 runtime の測定結果を示す。

外部 decoder の fork は初期条件にしない。public/native API と platform adapter で契約を満たせる限り upstream pin を利用する。必要な error vector、iteration、convergence、original cost が取得できない、または再現可能な不具合が契約を妨げる場合に限り、最小再現例と upstream source の根拠を用意し、変更範囲を定める。fork/patch を採用した場合は、その repository、commit、patch hash、upstream base、差分の意味を明記する。標準 package の名称・version だけで fork を隠さない。

一次資料: [joblib Parallel batching](https://joblib.readthedocs.io/en/stable/generated/joblib.Parallel.html)、[threadpoolctl supported libraries / limitations](https://github.com/joblib/threadpoolctl)、[psutil memory API](https://psutil.readthedocs.io/en/latest/#psutil.Process.memory_info)。

## 4. Version 固定と検証記録

Stim/PyMatching の確認済み API version と Relay の source pin を維持して integration test を開始する。環境完成後に Conda package build、pip resolved versions、direct URL、利用した wheel/hash、platform を保存し、portable specification と実行環境 lock を区別する。将来の upgrade は変更した依存関係に関係する contract test を通して採用する。

rsmf 0.2.1 では `formatter.figure(...)` の返り値は Figure、`aspect_ratio` は高さ / 幅である。旧 documentation と矛盾する場合は採用 version の実装と実描画を確認する。`rsmf.setup` の import 成功だけを figure test の代わりにしない。

一次資料: [rsmf package metadata](https://pypi.org/project/rsmf/0.2.1/)、[formatter implementation](https://github.com/johannesjmeyer/rsmf/blob/master/rsmf/abstract_formatter.py)、[Matplotlib PGF rendering](https://matplotlib.org/stable/users/explain/text/pgf.html)。

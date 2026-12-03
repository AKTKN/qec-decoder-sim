# qec-decoder-sim: metadata benchmark platform v1 実装仕様

状態: 合意した設計の実装用 snapshot。以下の API、CLI、YAML は新 API の実装対象であり、現行 runner の API ではない。既存のローカル試作は完成実装として扱わない。

進行と gate は [PHASES.md](../development/PHASES.md)、最終10,000-shot実験と図の条件は [SMOKE_AND_FIGURE.md](../development/SMOKE_AND_FIGURE.md) を参照する。第9節の調査結果は過去の別環境でのAPI probeであり、ローカル環境のgate合格を表さない。

## 1. 初期実装の範囲

外部の decoder 解析 repository が Python API から実験を呼び出せる benchmark runtime を実装する。内部 example も同じ API を使う。プラットフォームは回路・DEM・sampling・worker・保存・基本集計を担当し、decoder 固有の詳細解析は呼び出し側が担当する。

- Stim 標準 `surface_code:rotated_memory_z`。
- 距離 `5, 7, 9`、rounds は距離と等しい。
- 物理エラー率 `0.0008, 0.001, 0.002, 0.003`。
- PyMatching と Relay-BP。
- `xyz`: 全 X/Z detector を使用。PyMatching は native correlated matching。
- `z_only`: Z detector のみを使用。PyMatching は通常の matching。
- 12 個の物理条件ごとに同じ shot を 4 通りの decoder/mode に渡す。合計 48 評価条件。
- 共通の decoder 出力は `estimated_obs_value` と `correction_weight`。追加の科学的出力は decoder 固有 metadata。
- catalog repository、分散 scheduler、GPU 実行、汎用 trace storage は初期実装の範囲外。

surface code の形状が未指定だったため、初期 example は rotated planar code とする。generator 名は設定と manifest に保存する。

## 2. 物理モデル、sampling、decoder view

今回の uniform circuit-level noise を次の呼び出しで定義する。

```python
circuit = stim.Circuit.generated(
    "surface_code:rotated_memory_z",
    distance=d,
    rounds=d,
    after_clifford_depolarization=p,
    before_round_data_depolarization=p,
    before_measure_flip_probability=p,
    after_reset_flip_probability=p,
)
sampling_dem = circuit.detector_error_model(
    decompose_errors=False,
    approximate_disjoint_errors=False,
    allow_gauge_detectors=False,
)
```

この 4 パラメータをすべて `p` とする recipe を保存する。「uniform」という名前だけを保存しない。追加の idle noise は挿入しない。

sampling は全 detector を含む undecomposed DEM から行う。`compile_sampler(...).sample(shots=..., bit_packed=True, return_errors=False)` の detector と observable を全 decoder/mode で共有する。巨大な実際の error-mechanism 配列は取得しない。circuit sampler は検証・選択可能な backend として残せるが、両 sampler の同じ seed が同じ shot を生成するとは扱わない。

`DEPOLARIZE1/2` の independent-error 表現は今回の確率範囲で厳密に構成できるため、この recipe には `approximate_disjoint_errors=True` は不要である。[S1]

### Detector の種類と Z-only projection

Stim 標準 surface circuit の detector 座標は `(x, y, t)` であり、既存の Chromobius 用第 4 座標フィルタを流用しない。初期 provider では、終端 `M` から data qubit 集合を得て、`without_noise().detecting_regions(targets=["D"])` の data-qubit 部分を調べ、各 detector を pure X / pure Z と分類する。空集合または混合 Pauli の場合は unsupported として停止する。この分類は本 generator に限定した契約とする。

Z-only view は X-type `DETECTOR` 注釈だけを除いた circuit から生成する。物理 gate、noise、measurement、reset、`OBSERVABLE_INCLUDE` は維持する。`view_detector_id -> full_detector_id` を明示的な配列で保存する。

初期実装では対象規模が限定されるため、view 構築時に circuit を flatten してもよい。元の circuit はそのまま保存し、view artifact と区別する。REPEAT を保存する最適化は provider 内部で追加可能とする。

| d = rounds | 全 detector | Z detector | X detector |
|---:|---:|---:|---:|
| 5 | 120 | 72 | 48 |
| 7 | 336 | 192 | 144 |
| 9 | 720 | 400 | 320 |

今回の奇数距離では、`r=rounds` に対して全 detector 数は `r(d²−1)`、Z detector 数は `(r+1)(d²−1)/2`。provider の検証に使用する。

| Decoder / mode | Decoder に渡すモデル |
|---|---|
| PyMatching / xyz | 全 detector を含む decomposed DEM、`^` を保存し correlations を有効化 |
| PyMatching / z_only | Z-view DEM。今回の回路では graphlike。correlations は無効 |
| Relay-BP / xyz | 全 detector を含む raw DEM からの H、O、事前確率 |
| Relay-BP / z_only | Z-view raw DEM からの H、O、事前確率 |

PyMatching 用 DEM は `decompose_errors=True, ignore_decomposition_failures=False, approximate_disjoint_errors=False` で構築する。`^` は同一 error event の分解を表すため、独立した error instructions に分割しない。[S2]

Relay 用行列では raw DEM の一つの error instruction を一つの確率変数とし、detector incidence を H、observable incidence を O とする。X/Z detector を含む hyperedge を独立な X/Z variable に分割しない。projection 後に detector support が空でも observable が残る項は保持する。同一 signature の統合が発生した場合の probability と mechanism index は view ごとの artifact に属する。

## 3. 出力契約

### 共通結果型

public API は batch を標準にし、shot ごとの Python object を全件作らない。次は提案する最小契約である。

```python
from dataclasses import dataclass
from typing import Mapping
import numpy as np
from numpy.typing import NDArray

@dataclass(frozen=True, slots=True)
class DecoderBatch:
    estimated_obs_value: NDArray[np.bool_]   # (B, K)
    correction_weight: NDArray[np.float64]   # (B,)
    metadata: Mapping[str, NDArray]           # schema に従う column arrays

@dataclass(frozen=True, slots=True)
class CorrectionWeightSpec:
    formula: str            # "prior_log_odds_sum"
    variable_domain: str    # "dem_mechanism" / "matching_graph_edge"
    probability_source: str # "raw_dem" / "pre_correlation_graph"
    model_hash: str
    log_base: str = "e"

@dataclass(frozen=True, slots=True)
class MetadataField:
    name: str
    dtype: str
    trailing_shape: tuple[int, ...]
    description: str
    unit: str | None = None
```

`K` は observable 数で、今回も `(B, 1)` を維持する。`estimated_obs_value` は Stim の observable flip の推定値であり、±1 の測定固有値ではない。`correction_weight` は float64 の事前 LLR 和とする。

metadata は名前空間を付ける。今回必須なのは `relay_bp.iterations: uint32[B]` と `relay_bp.converged: bool[B]`。iteration、convergence を共通必須 field に昇格させない。metadata schema と version は実験開始時に固定し、shape/dtype/要求 field が未対応なら実行前にエラーとする。object-dtype array、任意 Python object、shot ごとの大きな dict は保存・IPC 契約にしない。

dataclass の `frozen=True` は NumPy buffer を不変にしない。adapter は native が再利用する buffer をそのまま返さず、所有権を移せる配列または必要な copy を返す。

### framework の envelope

decoder の共通出力とは別に、framework が次を保持する。

- `SampleBlock`: `sample_set_id`, `block_id`, `shot_start`, 有効 shot 数、packed detector、actual observable。
- `EvaluatedBatch`: `sample_set_id`, `shot_id` 配列、`decoder_case_id`, `DecoderBatch`, actual observable、logical mismatch。worker の連続 block は `shot_start + count` でコンパクトに転送できる。
- `RunManifest`: resolved config、source/package versions、artifact hashes、detector maps、weight specifications、metadata schemas。
- `RunResult`: 保存先、基本集計、`iter_batches()` と遅延 `iter_shots()`。

actual observable と logical mismatch は decoder に入力しない。reader は一つの batch に異なる decoder case を混ぜない。shot の完了順序を保証せず ID で対応付ける。`iter_shots()` は必要時だけ view を作り、全 shot の object 化はしない。

### correction_weight の意味

ユーザーと確認した定義は、各 decoder の推定変数に対する

`W(e_hat) = Σ_j e_hat[j] log((1 − p[j]) / p[j])`

である。ここで `p[j]` は YAML の単一 physical error rate ではなく、対象 mechanism / edge の確率である。PyMatching では復号前の merged graph edge probability、Relay-BP では decoder に渡した DEM mechanism probability を使う。両者の参照モデルは `CorrectionWeightSpec` と artifact で特定する。重みの値を同一 raw-DEM likelihood とみなして直接比較しない。XYZ と Z-only の間でも projection・統合により変数と確率が変わる。

## 4. Native adapters

### PyMatching

既存 registry の correlated MWPM は BeliefMatching に分岐するため、新しい `pymatching` adapter は native PyMatching を直接呼ぶ。

correlated mode では構築時と decode 時の両方で `enable_correlations=True` を指定する。`decode_batch(return_weights=True, enable_correlations=True)` の weight は相関処理後の重みなので、共通 `correction_weight` には使用しない。[S3]

初期実装は次の方法とする。

1. 構築時の graph edge table を保持する。edge endpoints、元の weight、probability、observable fault IDs を保存する。
2. shot ごとに `decode_to_edges_array(..., enable_correlations=...)` を一度呼ぶ。
3. 同じ edge set から observable fault IDs の XOR と元の edge weights の和を計算する。端点順序と boundary の `-1` / `None` 表現を正規化し、edge incidence は modulo 2 で扱う。
4. native graph object は worker 内で再利用する。

公開 API の edge 出力は shot 単位なので、初期 adapter は batch の内部で shot loop を行う。重み取得のために二度 decode しない。これは correlated algorithm 内部の two-pass 処理とは別の問題である。

この方法で得られるのは merged graph の correction である。hyperedge 分解と parallel-edge 統合により、元の raw DEM mechanism vector は一意には復元できない。[S3]

将来必要になった場合のみ、synthetic fault IDs または upstream の batch-edge API により最適化する。physical observable と内部 marker を混同しない検証が必要なため、初期実装の必須機能にしない。

### Relay-BP

platform が確定した sparse H と probability vector を `relay_bp.RelayDecoderF64` に直接渡す。observable map O は adapter が保持し、native result の decoding から observable を計算する。Sinter wrapper を経由しない。`decode_detailed` または小さな `decode_detailed_batch` を使用する。[S4]

同じ result の `decoding` を一度取り出し、`O @ e_hat mod 2` と事前 LLR の内積を計算する。`posterior_ratios` は weight の計算に使わない。

- `relay_bp.iterations`: 初期 BP stage と実行された全 relay stage の iteration 総数。
- `relay_bp.converged`: native `success`、すなわち `H @ e_hat mod 2 == syndrome`。
- 指定した `stop_nconv` の回数に到達したかどうかとは異なる。
- 全 stage が未収束の場合、確認した実装は初期 stage の候補を返す。その候補の observable と weight を保存し、`converged=False` を付ける。
- native `max_iter` は選ばれた stage の上限であり、総探索予算ではない。総上限は設定から `pre_iter + num_sets * set_max_iter` として保持する。[S5]

確認した upstream commit `5eb5b8fc61b2169066962ef90e4a6826024b5565` は各 shot の開始時に RNG を設定 seed から再初期化する。古い版にはこの挙動がないため、対応版を pin し worker 数・shot 順序・microbatch サイズの再現性を実機テストする。[S5]

`logging=False` とする。確認した native logging は固定ファイル `relay_logging.out` を利用するため、要求された metadata の取得には使用しない。[S5]

### 外部 package の登録

builtin adapter は短い名前で指定できる。外部 decoder には import path `package.module:create_decoder` を用意し、worker 内で factory を呼ぶ。factory は structural protocol を満たす object または関数 adapter を返せばよく、Sinter class の継承は要求しない。factory の import path と JSON/YAML で表せる parameters を送信し、native C++/Rust decoder object は pickle しない。

adapter descriptor は入力 DEM の要求、weight specification、metadata schema を宣言する。builtins については preflight で graph/matrix artifact と schema を確定し、worker が同じモデルを構築したことを確認する。

## 5. 自動調整を既定とする並列実行

独自の bounded scheduler を標準ライブラリの process pool / multiprocessing 上に実装する。Sinter の private worker API には依存しない。初期実装は single-node の process workers とし、start method は `spawn`。

通常の YAML では `execution.cpus` を指定し、実行 task shots、decoder microbatch、in-flight 上限、writer buffer、row group、segment、cache 集約は自動設定とする。`memory_limit`、checkpoint の目標間隔、scratch directory は必要な場合だけ人間に分かる単位で指定できる。数値を固定する高度な overrides は第 10 節に分離する。

`cpus` は decoder と coordinator/writer を含む CPU budget の上限とする。実際の worker 数は、割当 CPU、native threads、decoder の常駐メモリ、writer の必要量から開始時に決め、解決値を表示する。pool の process 数を頻繁には変更しない。

一つの execution work item は、連続する shot 範囲と decoder case の集合である。通常は同じ入力に対して 4 通りの decoder/mode を順次実行し、小さい columnar results を返す。sampling data を各 decoder へ IPC で複製しない。decoder 固有 native state は worker 内に保持し、model cache の個数に上限を設ける。

各種 batch の意味を分離する。

| 単位 | 初期方針 | 役割 |
|---|---:|---|
| sampling block | seed scheme で定める固定単位。v1 案は 256 shots | 入力 shot の再現性 |
| execution task | 実測時間から自動増減。block の束または slice | 負荷分散、IPC overhead |
| decoder microbatch | native memory と throughput から自動選択 | native scratch memory の上限 |
| storage row group | schema の bytes/row と writer budget から自動選択 | columnar I/O |
| storage segment | 初期 target 128 MiB、checkpoint 条件で早期 close | file 数、checkpoint 単位 |

256 shots と 128 MiB は測定済みの最適値ではなく、検証対象の policy 初期値である。PyMatching の edge API は 1 shot 単位で呼び出すため、その native microbatch は 1 のまま execution task をまとめる。

Relay の native detailed batch は各 shot の posterior vector 等を保持する。返却 metadata を scalar に絞るだけでは native の peak memory は減らない。[S5] d=9, p=0.001 の raw DEM には 13,937 error terms があった。4,096 shots 分の float64 posterior だけで `4096 * 13937 * 8 = 456,687,616 bytes`、約 435.5 MiB となる。32-shot microbatch ならこの配列部分は約 3.4 MiB になる。これは decoder 本体や他の copy を含まない。

detector は block 内では little-endian bit-packed のまま保持し、decoder の microbatch に必要な部分だけ展開する。d=9 では 90 bytes/shot。full error vector、posterior、iteration trace は default では IPC・保存対象にしない。scalar metadata は結果を受け取った直後に取り出し native result を解放する。

投入 work 数と結果の予約 byte 数の両方に上限を置く。writer が遅ければ新規投入を停止する。worker 数、native threads、model cache、microbatch、IPC buffers、writer buffers を同じ予算で評価する。Python 側の byte 予算だけで native の RSS を厳密に制御できるとは扱わず、代表ケースの peak RSS を計測する。開始時の calibration と runtime controller の具体案は第 10 節に定義する。

native parallelism は初期 example で 1 thread に固定する。process worker と Relay 内部 parallel runner の二重並列化はしない。

worker crash と solver の未収束は分ける。crash / I/O error は block の限定的な再試行または実験停止とし、架空のゼロ出力や scientific failure row に置換しない。sampling、adapter execution、保存の時間は block / run 単位で記録する。adapter execution は metadata 抽出を含むと定義し、per-shot timer の追加 cost は default で導入しない。

### Seed と同一 shot の定義

`block_seed = stable_hash(root_seed, sample_model_hash, block_id, seed_scheme_version)` から 64-bit seed を得る。worker ID、PID、完了順序、decoder 名は sampling seed に入れない。Python の組込み `hash()` は使わない。

Stim の sampling call の分割は再現性に影響するため、sampling block サイズは immutable sampling spec に含める。[S6] execution task が複数の block を束ねても、各 block の独立 seed と sample 呼出しを維持する。小さい task では同じ固定 block を生成して必要な slice を使い、worker 内の上限付き input cache で再利用する。複数 block の sampling を一回の大きな sample 呼出しに置き換えない。

最終 block も常に所定 block size を sampling して有効 prefix を使えば、総 shot 数の拡張時にも既存 prefix を維持できる。再現性の対象は固定した Stim 版・実行環境・sampling call 規約の下での worker 数や scheduling の変更とする。別途 sampling block を自動選択する機能を追加する場合も、本 sampling 開始前に選択値を固定し、resume では再選択しない。

decoder seed は sampling seed と分離する。今回の Relay pin では固定 decoder seed を使い、worker ごとに異なる seed にしない。

## 6. 保存、返却、再開

初期保存 backend は scalar/小規模 columnar metadata に適した Arrow/Parquet とする。PyArrow は実行 extra の依存とする。HDF5/Zarr は高次元 trace が実際に必要になってから別 sink として追加できる。

parent の single writer が decoder schema ごとに row group を集約する。file は chunk ごとでなく、一定規模の segment として作る。今回なら主な schema は PyMatching と Relay の二つで、d、p、mode ごとに小 file を作る partitioning は行わない。小規模 run は終了時に端数 segment を閉じる。

writer は小さい結果 batch を byte 上限付きで coalesce してから書く。ParquetWriter の 1 回ごとの `row_group_size` 上限だけで、複数の小さい write が自動的に一つの大きな row group になるとは扱わない。自前 coalescer または Arrow の streaming dataset writer の `min_rows_per_group` を使う。[S10]

保存物:

- immutable run manifest と resolved YAML。
- 12 回路と raw / decoder-view DEM、detector map、weight model の hash 付き artifacts。
- shot ID、条件 ID、common output、decoder metadata、actual observable を含む Parquet segments。
- 基本集計 JSON/CSV と progress manifest。

大量の detector/error traces は default では保存しない。必要な入力を再生成できる sampling identity を持たせる。異なる環境でも bit 単位の完全 replay が必要な場合は入力保存を明示的に選択し、同じ segment 方針で保存する。

### Commit / resume の単位

1. 完全に返却された結果範囲を buffer に入れる。通常の work item は 4 decoder/mode をまとめて返す。
2. 関連する Parquet segments を閉じる。node-local staging を使う場合は共有 filesystem の一時名へコピーを完了する。
3. 同じ destination filesystem 内で final 名へ rename し、checksum を確認する。
4. 全関連 segments と正確な `(sample_set_id, decoder_case_id, shot range)` 集合を含む progress manifest を atomic replace する。
5. この manifest が参照する範囲だけを committed として集計・再開に利用する。

POSIX filesystem の durable commit では、segment データの同期、rename と directory 同期、manifest 一時 file の同期、replace と directory 同期の順を守る。close や atomic rename だけを durable storage への確定とみなさない。filesystem が提供する同期保証の範囲で実行し、同期が失敗した場合は committed と記録しない。[S18]

複数 decoder の file 更新の途中で停止しても、manifest が参照しない孤立 segment は採用しない。未 commit の範囲は同じ入力を再生成して計算する。out-of-order 完了に対応するため、完了 ID の最大値だけを checkpoint にしない。execution task ID は一時的な識別子とし、結果の identity にしない。これにより task の分割や統合を変更して再開できる。

graceful shutdown では新規投入を停止し、完了済み block を flush して segment を閉じる。長い job で再計算量を制限する場合は、例えば 600 秒の `max_uncommitted_seconds` も設定できる。時間による flush は小さい segment を生むため、checkpoint 頻度と file 数の trade-off を設定で明示し、chunk ごとの checkpoint は行わない。

checkpoint / resume により小 file が多数生じた場合は、schema と sample identity の互換性を検証し、bounded streaming compaction で統合できる。元 file を先に削除せず、新 segment と新しい manifest generation を公開した後、参照されなくなった旧 segment を回収する。集約は一つの writer/compactor に制限し、通常の保存が滞留している間は compaction を抑える。node-local cache は永続 checkpoint と区別する。

immutable scientific spec と runtime resource spec は分離する。worker 数・writer segment size の変更は同じ結果 ID で再開可能とし、回路・DEM・decoder parameters・sampling block 規約・metadata schema の変更は拒否または新 run とする。

`run(...)` は全結果配列ではなく `RunResult` を返す。`result.iter_batches()` は committed storage を必要な列だけ読み、解析 package は順次処理できる。実行中 callback を設ける場合は parent で呼び、未 commit callback は再開時に再送され得ることと `(sample_set_id, decoder_case_id, shot_id)` を明示する。初期 public contract は永続化後の読み出しを標準とする。

## 7. Public API と example

提案 API:

```python
from qec_decoder_sim.benchmark import ExperimentSpec, run

spec = ExperimentSpec.from_yaml("surface_memory_z.yaml")
result = run(spec)

for batch in result.iter_batches(decoder="relay_bp", mode="xyz"):
    predictions = batch.decoder.estimated_obs_value
    weights = batch.decoder.correction_weight
    iterations = batch.decoder.metadata["relay_bp.iterations"]
    converged = batch.decoder.metadata["relay_bp.converged"]
    # 解析コードはこの repository 側に置く。
```

CLI、internal example、外部 package はこの `run` を共有する。shell script に実験ロジックを書かない。

最終 smoke 用 YAML template（P01/P07 で実装 schema と整合させる。10,000 は固定した検証予算であり、誤り率精度の保証ではない）:

```yaml
schema_version: 1
experiment:
  name: surface_memory_z_baseline
  generator: stim.surface_code.rotated_memory_z
  distances: [5, 7, 9]
  rounds: distance
  p_values: [0.0008, 0.001, 0.002, 0.003]
  noise:
    after_clifford_depolarization: p
    before_round_data_depolarization: p
    before_measure_flip_probability: p
    after_reset_flip_probability: p
  modes: [xyz, z_only]

sampling:
  backend: dem
  shots_per_point: 10000
  root_seed: 20261203

decoders:
  - id: pymatching
    adapter: pymatching
    parameters: {}
    mode_overrides:
      xyz: {enable_correlations: true}
      z_only: {enable_correlations: false}
    metadata: []

  - id: relay_bp
    adapter: relay_bp
    parameters:
      implementation: RelayDecoderF64
      alpha: null
      alpha_iteration_scaling_factor: 1.0
      gamma0: 0.1
      pre_iter: 80
      num_sets: 300
      set_max_iter: 60
      gamma_dist_interval: [-0.24, 0.66]
      stop_nconv: 1
      stopping_criterion: nconv
      logging: false
      seed: 0
    metadata: [relay_bp.iterations, relay_bp.converged]

execution:
  cpus: 4
  memory_limit: auto

storage:
  path: ../../results/surface_memory_z_smoke
  format: parquet
  scratch_directory: auto
  checkpoint_interval: auto
  compaction: auto
  save_detectors: false
```

`p` と `distance` は schema に定義した置換語だけを受け入れ、任意の式を eval しない。unknown keys、未対応 metadata、矛盾した mode と correlated 設定は preflight で拒否する。解決後の全値を保存する。storage の相対 path は YAML の所在 directory を基準に解決し、呼び出し元の current directory に依存させない。

Relay parameters は確認した native defaults を明示した starting preset であり、この実験に最適化済みとはしない。[S4, S5] 依存パッケージの版と Relay source commit は example の lockfile で固定し、manifest に実際の版を記録する。

shell example の提案:

```bash
#!/usr/bin/env bash
set -euo pipefail
config="${1:?Usage: run.sh CONFIG [CLI overrides]}"
shift
python -m qec_decoder_sim.benchmark run --config "$config" "$@"
```

実装後の呼び出し例:

```bash
bash examples/surface_memory_z/run.sh examples/surface_memory_z/baseline_10k.yaml
```

基本集計は d-round memory の observable mismatch 数と総 shots を保存する。未収束 shot を除外しない。Relay の nonconvergence は別件数として集計し、必要なら example 側で `logical_mismatch OR not converged` の failure 指標を明示的に作る。run-level で per-round rate に暗黙変換しない。iteration 分布、weight 分布、conditioned plots は example / 外部解析側に置く。

## 8. モジュール配置と既存コードの扱い

| 配置案 | 責務 |
|---|---|
| `benchmark/models.py` | 共通 dataclasses、protocol、metadata schema、weight specification |
| `benchmark/config.py` | YAML load、検証、sweep 展開、resolved config |
| `benchmark/prepare.py` | physical experiment と decoder views/artifacts の準備 |
| `benchmark/providers/stim_surface.py` | この Stim generator、detector basis 分類 |
| `benchmark/dem.py` | raw DEM から H/O/prior、index mapping、projection 検証 |
| `benchmark/adapters/` | registry、関数 adapter、PyMatching、Relay-BP |
| `benchmark/runtime/` | resource discovery、calibration、adaptive controller、bounded scheduler、worker、seed、再試行 |
| `benchmark/storage/` | sink protocol、Parquet writer、manifest、result reader |
| `benchmark/api.py`, `__init__.py`, `__main__.py` | Python API と CLI |
| `examples/surface_memory_z/` | YAML、shell、lockfile、基本解析 example |

初期段階では既存 runner と legacy scripts を互換経路として維持し、新 API からは依存しない。既存 `circuits/__init__.py` の eager optional import を避け、新 provider は直接 Stim を使う。core import のために `quits`、BeliefMatching、color-code 関連 package を要求しない。

既存の trial dataclasses/adapters は新契約に揃えて整理する。catalog 草案を今回の runtime に組み込まない。generated output の整理と既存 entry point の deprecation は新 baseline の受け入れ後に行う。

## 9. 実装順と受け入れ条件

以下は責務の導入順の概略である。実際の工程番号、依存関係、commit/push gate は [PHASES.md](../development/PHASES.md) の P00–P08 に従う。

1. **契約と準備処理**: output fields、weight descriptors、metadata schema、12 回路、detector maps、DEM artifacts を確定する。
2. **serial reference path**: 同じ sampled block から 4 条件を実行し native outputs と比較する。重みは同じ最終 correction から算出する。
3. **bounded workers と writer**: serial path を worker 内へ移し、buffer 制限、segment commit、resume を実装する。
4. **公開 API / YAML / shell**: example と外部最小 package の双方から同じ API を呼ぶ。
5. **legacy 整理**: 既存の public import と script の互換確認後に役割を明示する。

受け入れテスト:

- 全 12 条件で strict raw/decomposed DEM の生成、detector counts、observable 数を確認。
- 同一 measurement records を full / Z-only m2d converter に入力し、detector column projection と observable が一致することを確認。
- detectorless logical error を保持する小さい人工例を確認。
- PyMatching の edge XOR と native predicted observables が一致し、prior weight が reweighted objective と取り違えられていないことを確認。
- Relay の H/O/prior と native error vector から両共通 field が計算され、converged と syndrome consistency が一致することを確認。
- worker 数 1 / 2、execution task の自動分割・統合、完了順序、許可した microbatch 変更、interrupt / resume で ID と科学的結果が一致することを確認。timing と storage layout は一致対象にしない。
- segment 公開と progress manifest 更新の間の中断、duplicate work result、設定不一致の resume、compaction 中断と manifest generation の切替を確認。
- 完了 block 数に比例する file 生成がないこと、buffers が設定上限を超えて蓄積しないこと、代表ケースの peak RSS を確認。
- repository 外の最小 analysis package から install 済み API を呼び、全 decoder metadata を読めることを確認。

### 設計調査で実施した確認と未実施部分（historical evidence）

Stim 1.16.0 で全 12 条件の strict DEM 構築が成功した。d=5/7/9 各 1,000 shots の measurement replay で full と Z-only の observable / detector projection が一致した。p=0.001 では、raw DEM を射影・統合した signature と Z-view circuit からの DEM が一致し、確率差の最大値は約 1.7e-16 だった。

PyMatching 2.4.0 と Stim 1.16.0 を用い、12 条件 × 128 shots の小規模 API probe で、correlated `decode_batch` の observable と `decode_to_edges_array` から計算した observable が全 1,536 shots で一致した。native return_weights と元の graph weight の和は実際に異なった。この確認は論理誤り率 benchmark ではない。

Relay は上記 pinned source の API と semantics を確認した。今回の段階では native runtime との統合テスト、parallel runtime、Parquet writer、new CLI、48 条件の本 benchmark は未実装・未実行。

## 10. 自動 resource planning と runtime feedback

この節は追加の設計要求を反映した実装方針である。自動調整 controller 自体はまだ実装していない。既存 library の機能と、本 package で実装する policy を分けて扱う。

### 10.1 Public settings と internal controls

通常の利用では CPU 数と実験条件を指定する。任意の指定として `memory_limit: "24GiB"`、`checkpoint_interval: "5m"`、`scratch_directory` を認める。省略した細かい execution/storage parameter は `auto` とする。

| 内部 parameter | 主な観測値 | 自動制御 |
|---|---|---|
| execution task shots | case ごとの秒/shot、残り shots | 目標 task 時間から次のサイズを算出 |
| native microbatch | throughput、native peak RSS、既知の配列サイズ | memory 内で throughput がほぼ飽和する小さい候補を選択 |
| resident worker 数 | CPU 割当、model 常駐メモリ | 開始時に上限を決定 |
| active work / in-flight 上限 | queue bytes、writer throughput、RSS | byte reservation と admission control |
| result message のサイズ | IPC cost、結果 bytes、経過時間 | 時間と bytes のどちらか先に上限へ達したら送信 |
| row group | Arrow bytes/row、writer budget | byte target を row 数へ変換 |
| segment | compressed bytes、checkpoint age | サイズ到達または checkpoint 条件で close |
| local cache | free space、filesystem 種類、未公開 bytes | quota と排出速度を制御 |
| compaction | 小 file 数、総 bytes、writer backlog | 条件付きで複数の closed segment を統合 |
| native threads | 割当 CPU と process 数 | 初期 adapter は逐次 native 呼出し、対応 thread pools は 1 |

Sinter の現行参照実装も、小 batch の実行時間 feedback と結果通知の集約を分けている。確認した `CompiledRampThrottledSampler` は初期 1 shot、既定 target 1 秒で、時間が target の 1.3 倍を超えれば半減、0.3 倍以下なら倍増する。これは全 task の終了時刻を等しくする仕組みではない。また Sinter の結果は集計値なので、今回の per-shot arrays には追加の byte budget が必要である。[S9]

### 10.2 Resource discovery

CPU は user budget、process affinity、container quota、batch scheduler の割当を確認する。host の `os.cpu_count()` だけから使える CPU を決めない。joblib/loky の `cpu_count()` は CFS quota と affinity を考慮する既存実装として利用候補になる。[S11]

memory は explicit limit、job allocation、cgroup 階層の制約、host の available memory を組み合わせる。cgroup v2 では `memory.max` と `memory.current` が重要で、ancestor の制約も確認する。[S14] discovery 結果に取得元と unknown な項目を記録する。割当が分からない共有 node では host RAM 全体を利用可能と推定せず、保守的 fallback を表示し、利用者が memory limit を明示できるようにする。

scratch は job が提供する temporary directory 等を候補にし、書込み可否・空き容量・filesystem を調べる。tmpfs は disk spill とみなさず RAM budget に含める。共有 filesystem の最大性能を探すための大量の試験書込みは行わず、通常の結果書込みから throughput を観測する。

### 10.3 Calibration

最初は少数 worker と小さい native microbatch で開始する。decoder/model の構築時間と、定常 decode 時間を別に計測する。物理条件や decoder setup が異なれば別の speed/memory profile を保持し、全条件の平均だけを使わない。

初期の production shots を calibration に兼用し、全結果を一度ずつ保存する。別の pilot を使う場合はあらかじめ別 seed namespace に分け、production への採否を decode の成否で決めない。

microbatch は小さい候補から段階的に増やす。例えば 1, 4, 16, 32, 64 の候補を、既知の native buffer サイズと残り memory を満たす範囲で測定する。提案する選択規則は「観測した最良 throughput の 95% 以上に達する最小 microbatch」。95% は調整可能な internal policy 初期値であり、既存 library が保証する値ではない。

prototype の適合テストで batch 分割不変性を確認した adapter だけに、この調整を適用する。Relay の iteration budget、num_sets、stopping criterion、gamma、precision 等は科学的設定として固定し、runtime tuning は変更しない。

### 10.4 Execution task controller

case j の task k が n shots を t 秒で処理したら、秒/shot を次で更新する。

`c_hat[j] <- (1-alpha) * c_hat[j] + alpha * t / n`

次の希望 shot 数は `max(1, floor(target_task_seconds / c_hat[j]))`。初期 policy 例は target 1 秒、alpha 0.2。時間 feedback の変化は原則 1/2〜2 倍に制限し、その後に残り shot 数、result bytes、memory、worker が最後に遊ばないための分割数によって cap する。resource cap は時間制御の変化率制限より優先する。1 shot も資源内に収まらない場合は 0-shot task を繰り返さず、理由を示して停止する。これらは本 runtime の提案で、Sinter の実装に EWMA があるという意味ではない。

大きい work は固定 sampling block の整数個に丸め、小さい work には block slice を使える。どちらでも固定 block の seed と sample call size は維持する。未実行 work は idle worker に動的に割り当て、最後に巨大 task が一つ残る場合は次回投入から分割を小さくする。model rebuild を繰り返さないよう、worker の model locality も配慮する。

1 shot の native call 自体が target より長い場合は、その call の完了時間が下限になる。task-size controller は native call を短縮するために iteration budget を変えない。遅い shot を未記録のまま除外せず、途中統計には未完了範囲があることを示す。確定した比較には共通の完了 shot 集合を使う。

### 10.5 Memory admission と feedback の優先順位

初期 memory plan は概ね次の形とする。

`M = M_parent + W_resident * M_model + A_active * M_scratch(microbatch) + M_input_cache + M_IPC + M_writer`

共有 memory、native result copy、serialization の同時保持も考慮する。配列サイズによる見積りと RSS 計測を併用し、hard allocation に headroom を残す。RSS の polling は瞬間的 peak を見逃し得るため、単独で memory ceiling を保証する仕組みとはしない。[S12]

結果 bytes は submit 前に予約する。予約は worker result が parent に到着しただけでは解放せず、buffer 所有権を writer へ移し、実際に保持領域が解放されるまで accounting を続ける。予測を上回る metadata が来る場合は schema と request の byte 上限で扱う。

writer queue が high-water mark を超えたら新規 work の投入を止め、low-water mark まで排出されたら再開する。初期 policy の例は予約 pool の 80% / 50%。実行済み task の結果を受け取る容量は先に確保する。writer は memory 圧迫時には目標 row group 未満でも flush できる設計とし、満杯の buffer のまま追加行を待つ deadlock を避ける。

制御の優先順位は、resource limits、backpressure、throughput 調整の順とする。task size は task 完了ごとに更新できるが、microbatch と writer targets はより遅い周期で見直し、複数 controller が一度に大きく変化することを避ける。

active work を減らしても、idle worker の常駐 model memory は残る。process 数を減らして memory を解放する必要が生じた場合は、checkpoint 境界で pool を再作成する。ProcessPoolExecutor の private state を使って live resize しない。[S16]

### 10.6 Writer、cache、compaction

観測した Arrow bytes/row を s、row group の byte budget を B として、目標 rows を `floor(B/s)` から設定する。row 数にも上限を置き、可変長 metadata が増えたときは bytes 側を優先する。Parquet の圧縮率は実際の書込みから更新する。segment target は writer の in-memory buffer 上限とは別であり、複数 row group を順次書き込めばよい。

新規の小結果はまず in-memory で集約し、sampling block / microbatch / execution task ごとの一時 file は作らない。残存する closed cache segment は checksum と sample/decoder identity が一致すれば再利用する。file が存在するという理由だけでは completed としない。

compaction は例えば「十分な数の小 segment があり、まとめるデータ量が目標 segment に近い」または「小 file 数が policy 上限に達した」場合に起動する。単一 compactor が bounded streaming read/write を行い、writer backlog が増えれば止める。毎 checkpoint で既存の大きな file 全体を書き換えない。compactor は置換案を parent に返し、通常 commit と共通の単一 coordinator が最新 manifest generation に対して更新を直列化する。公開後に旧 file の参照がなくなったことを確認して削除する。

checkpoint の既定目標間隔には保守的な数分単位の値を使い、metadata 更新 cost と job 終了までの余裕から調整できる。利用者が明示した interval は優先する。低出力 rate の実験では、短い checkpoint 間隔と大きい file size を同時に満たせないため、小 checkpoint segment を許容し、必要時に集約する。

### 10.7 使用する tools と分離境界

- `concurrent.futures` / multiprocessing: process 起動と task execution。Python >=3.10 の互換性を維持するため bounded submit を実装する。Python 3.14 の map buffersize だけに依存しない。[S16]
- `psutil`: RSS、CPU、process/thread、disk 状態。USS/PSS は頻繁な polling ではなく calibration の補助に使用する。[S12]
- `threadpoolctl`: 対応する BLAS/OpenMP の threads を制御する。任意の Rust/C++ thread pool を制御するものとは扱わず、Relay は逐次 native API を選ぶ。[S13]
- PyArrow: typed columns、coalescing の補助、Parquet。transaction と compaction policy は本 package 側に置く。[S10]
- joblib/loky: 軽量な代替 execution backend。auto batch は atomic task の束ね方を約 0.5 秒へ調整する機能であり、Relay の native microbatch や writer bytes を管理する機能とは区別する。[S11]
- Dask Distributed / dask-jobqueue: 複数 node、PBS/Slurm 連携を追加する段階の候補。native decoder scratch、sample identity、metadata contract は引き続き本 package が管理する。[S15, S17]

Dask の spill は managed results を対象とし、実行中 decoder の native scratch を縮小しない。pause は新 task の開始を止めるが、実行中 task は続く。[S15] この点は custom runtime にも同じく残るため、native microbatch 制御を adapter 側で保持する。

### 10.8 Manual overrides と監査可能性

高度な利用者は一部の値だけを固定できる。

```yaml
execution:
  cpus: 16
  memory_limit: "24GiB"
  tuning:
    task_shots: 8192
    decoder_microbatch_shots: 16
    max_in_flight_tasks: 12

storage:
  checkpoint_interval: "5m"
  tuning:
    row_group_bytes: "16MiB"
    segment_bytes: "128MiB"
```

省略した値は auto のままとする。明示値が resource limit や adapter capability と矛盾する場合は preflight で説明付きのエラーにする。手動値を黙って異なる値として実行しない。

初期 plan を `runtime_plan.json`、調整理由と少量の時系列を一つの `runtime_events.jsonl` にまとめる。調整イベントごとの file は作らない。保存する項目は CPU/memory 制約の出典、worker 数、case ごとの初期 microbatch、sampling scheme、task-size の推移、peak RSS、queue bytes、writer rate、compaction/commit の範囲である。runtime telemetry は decoder の二つの共通 per-shot fields とは別の run metadata とする。

自動制御の受け入れでは、速度差の大きい case、重い一部 shots、遅い writer、metadata 幅の違いを再現したテストを用意する。固定 task と adaptive task で全 shot の入力・結果が一致し、compaction と中断・再開で重複や欠落がなく、queue が bytes 上限内で推移することを確認する。

## 11. 最終 smoke と解析層の固定条件

各 `(d,p)` に対して valid `shot_id=0..9999` を四つの arms に共有する。120,000 unique valid physical shots、480,000 decoder rows、48 aggregate rows を機械検査する。256-shot block の padding と同一identityのretryは分母に加えず、非収束を除外しない。追加shotsでzero-error点を消す操作はしない。

memory experiment 全体の mismatch rate `P=k/N` から、独立・同確率のlogical toggle modelの inverseとして `q=(1-(1-2P)**(1/d))/2` を表示する。これは解析層のeffective per-round規約であり、coreの集計はraw countsを保持する。two-sided95%Clopper–Pearson intervalを求め、適用範囲 `[0,0.5]` 内でその端点を同じ変換に通す。zero-failure点は推定値0を保持し、log図に区間上端のupper-limit markerを表示する。

実際のrsmfを使ってPDFを作り、そのPDFからPNGを生成して視認確認する。4panelsの行はPyMatching/Relay-BP、列はxyz/z_only、各panelにd=5/7/9の3curvesを置く。caption、legend、interval、resolved configuration、source/environment identityを含めた細部は [SMOKE_AND_FIGURE.md](../development/SMOKE_AND_FIGURE.md) を受入条件とする。解析moduleはexample/外部package層に置き、decoder固有の解析責務をcoreへ戻さない。

P07で科学的revisionをfreezeする。P08中の科学的変更は該当gateへ戻って再検証し、新しいrun identityで必要なcasesを再実行する。図の体裁だけの変更は同じraw countsから再描画する。最終公開後の状態は `AWAITING_USER_REVIEW` とし、ユーザーが図を確認して承認した場合のみ受入完了とする。

## 一次資料

- [S1] [Stim: error analysis と exact depolarizing decomposition](https://github.com/quantumlib/Stim/blob/main/src/stim/cmd/command_analyze_errors.cc)
- [S2] [Stim: DEM file format](https://github.com/quantumlib/Stim/blob/main/doc/file_format_dem_detector_error_model.md)
- [S3] [PyMatching: native Python API source](https://github.com/oscarhiggott/PyMatching/blob/master/src/pymatching/matching.py)
- [S4] [Relay-BP repository と detailed APIs](https://github.com/trmue/relay)
- [S5] [Relay stage loop / RNG / iteration semantics, pinned source](https://github.com/trmue/relay/blob/5eb5b8fc61b2169066962ef90e4a6826024b5565/crates/relay_bp/src/bp/relay.rs), [convergence / result construction](https://github.com/trmue/relay/blob/5eb5b8fc61b2169066962ef90e4a6826024b5565/crates/relay_bp/src/bp/min_sum.rs), [Python result getters](https://github.com/trmue/relay/blob/5eb5b8fc61b2169066962ef90e4a6826024b5565/crates/relay_bp_py/src/decoder.rs)
- [S6] [Stim Python API: seeding and sampling conventions](https://github.com/quantumlib/Stim/wiki/Stim-v1.13-Python-API-Reference)
- [S7] [qec-decoder-sim existing decoder registry at inspected base](https://github.com/AKTKN/qec-decoder-sim/blob/cea5670142301cf832a17da05586929034068dd0/src/qec_decoder_sim/decoder/sinter_registry.py)
- [S8] [qec-decoder-sim existing detector utilities at inspected base](https://github.com/AKTKN/qec-decoder-sim/blob/cea5670142301cf832a17da05586929034068dd0/src/qec_decoder_sim/utils/dem_utils.py)
- [S9] [Sinter adaptive sampler](https://github.com/quantumlib/Stim/blob/main/glue/sample/src/sinter/_collection/_sampler_ramp_throttled.py), [manager](https://github.com/quantumlib/Stim/blob/main/glue/sample/src/sinter/_collection/_collection_manager.py), [worker result coalescing](https://github.com/quantumlib/Stim/blob/main/glue/sample/src/sinter/_collection/_collection_worker_state.py)
- [S10] [Arrow dataset writer and row-group aggregation](https://arrow.apache.org/docs/python/generated/pyarrow.dataset.write_dataset.html), [ParquetWriter](https://arrow.apache.org/docs/python/generated/pyarrow.parquet.ParquetWriter.html)
- [S11] [joblib adaptive dispatch batching](https://joblib.readthedocs.io/en/stable/generated/joblib.Parallel.html), [quota/affinity aware CPU count](https://joblib.readthedocs.io/en/stable/generated/joblib.cpu_count.html)
- [S12] [psutil process memory and resource observation](https://psutil.readthedocs.io/stable/)
- [S13] [threadpoolctl](https://github.com/joblib/threadpoolctl)
- [S14] [Linux cgroup v2](https://docs.kernel.org/admin-guide/cgroup-v2.html)
- [S15] [Dask worker memory management](https://distributed.dask.org/en/stable/worker-memory.html)
- [S16] [Python concurrent.futures](https://docs.python.org/3.14/library/concurrent.futures.html)
- [S17] [Dask-jobqueue PBSCluster](https://jobqueue.dask.org/en/latest/generated/dask_jobqueue.PBSCluster.html)
- [S18] [Linux fsync と directory entry の同期](https://man7.org/linux/man-pages/man2/fsync.2.html)

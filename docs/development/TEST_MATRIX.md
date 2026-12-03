# Validation matrix

この matrix は [PHASES.md](PHASES.md) の phase gate に対応する。各 module の意味のある unit tests、実際の native packages に対する integration tests、公開前の end-to-end 検証を分けて扱う。将来 phase の実装を先行 phase の gate に要求しない。

test path は実装対象の推奨名である。実際の配置を変更した場合は、ここに記す要件と実行済み command を対応付けて更新する。記載された command の存在や成功を推測で補完しない。

## 1. Evidence の契約

親は phase ごとに actual command、cwd、Conda 環境、exit code、passed/failed/skipped counts、skip の個別理由、対象 code identity を記録する。新しい untracked source がある場合、既存 HEAD SHA だけでは code identity にならない。対象 source/tests/config/lockfile の hash manifest 等を保存し、検証中に変更されていないことを確認する。

結果は `PASS`、`FAIL`、`SKIP_WITH_REASON`、`NOT_RUN`、`NOT_YET_OWNED` を区別する。P03 以降の必須 PyMatching/Relay native integration は `SKIP_WITH_REASON` を `PASS` として数えない。module import 時の `importorskip` だけで成功扱いにしない。optional legacy tests の skip は対象と理由を記録し、今回の required native tests と混ぜない。

review の実施形態も別に記録する。[CODEX_SETUP.md](CODEX_SETUP.md) の serial fallback では self-review を行って作業を継続できるが、独立 review は `NOT_RUN` とし、同じ agent の役割切替を独立 reviewer の承認として扱わない。機械的 test の条件は変更せず、未実施の独立 review は最終 handoff の制約として残す。

検証を実行する Python は `conda run --no-capture-output -n qec-decoder-sim python ...` で特定する。全 native test を毎 phase 実行する必要はないが、native adapter、依存 pin、DEM interpretation、batch semantics に変更があれば対応する native gate を再実行する。

worktree の source tests は [ENVIRONMENT.md](ENVIRONMENT.md) §4 に従い、`PYTHONPATH="$PWD/src"` と import-path assertion で検証対象を確認する。spawn worker と test subprocess の import 元も確認する。一方、P07 の installed-wheel external test は source `PYTHONPATH` を削除した subprocess で source tree 外から実行し、editable path や fixture の source-path injection による成功を認めない。

## 2. Phase / module matrix

| ID | Phase / module | 必須検証 | 独立した oracle / failure condition |
|---|---|---|---|
| ENV-01 | P00 / repository | remote、branch、HEAD、dirty changes、既存 instructions を読み取り記録 | user file を無断で stage/delete/reset しない。観測済み base commit への巻き戻しを要求しない |
| ENV-02 | P00 / environment | 指定 Conda 環境、Python、依存版、native source identity、import、rsmf PDF 生成 | shell activation や別 `.venv` の成功を代用しない |
| ENV-03 | P00 / baseline | 既存 tests を実行し、失敗・skip を分類 | 未実装の新 module を gate に要求せず、既存失敗を隠さない |
| MOD-01 | P01 / models | `estimated_obs_value` `(B,K)` bool、`correction_weight` `(B,)` float64、typed metadata | broadcasting による誤受理、K=1 の無断 squeeze、object dtype、batch 長不一致を拒否 |
| MOD-02 | P01 / ownership | native buffer 再利用後も返却済み結果が保持される | `frozen=True` だけで NumPy buffer が immutable になるとは扱わない |
| CFG-01 | P01 / config | 12 physical points、48 cases、mode/correlation、metadata、path resolution | unknown key、任意 eval、CWD 依存、矛盾した指定を拒否 |
| CFG-02 | P01 / identity | scientific spec と runtime policy の識別 | worker/task/storage tuning の変更だけで sample identity を変えない。decoder/model/seed 変更は検知 |
| PKG-01 | P01 / packaging | core import、package discovery、必要 module/data の wheel inclusion | core import が無関係な optional decoder/code dependency を要求しない |
| CIR-01 | P02 / Stim provider | 12 点の circuit generation、r=d、四つの noise knobs=p、observable 数=1 | generator 名・noise 引数を manifest と実際の circuit に照合 |
| CIR-02 | P02 / detector basis | d=5/7/9 の full/Z/X counts、data support の pure X/Z 分類 | Chromobius の第4座標フィルタを標準 Stim circuit へ流用しない |
| DEM-01 | P02 / DEM | strict raw/decomposed generation、H/O/prior、error target grouping | `^` の correlated components を独立 event にしない。native が無視する undecomposed term を黙認しない |
| DEM-02 | P02 / Z view | 同じ measurement records の m2d projection、一致する observables | 物理 gate/noise/measurement を削除していないことを比較 |
| DEM-03 | P02 / marginal | projected raw DEM の signature/probability、detectorless logical term | 同一 signature の独立 Bernoulli 合成式を oracle とする |
| SMP-01 | P02 / sampling | 固定256-shot blocks、独立 seed、slice/aggregate/order、末尾 prefix | 異なる task grouping で detector/observable bit が一致 |
| SMP-02 | P02 / privacy | decoder 入力は detector と固定 model 情報だけ | actual observable/error truth が factory/decode arguments に渡らない |
| PM-01 | P03 / PyMatching | native edge output、observable fault-ID XOR、boundary 正規化 | native observable predictions と比較。非ゼロ syndrome と boundary を含む |
| PM-02 | P03 / correlation | xyz は build/decode の両方で correlations 有効、z_only は通常 matching | BeliefMatching へ誤分岐しない。Y-related correlated fixture を含む |
| PM-03 | P03 / weight | 最終 edge set と復号前 graph prior の和 | correlated `return_weights` を共通 prior cost に流用していないことを検証 |
| REL-01 | P03 / Relay output | native `decoding` から O parity と prior LLR sum を再計算 | posterior ratios を prior と混同しない。metadata は native result と一致 |
| REL-02 | P03 / convergence | `success` と H parity、iteration の総数、未収束候補 | convergence と logical success を分ける。失敗を zero prediction に置換しない |
| REL-03 | P03 / reproducibility | pinned source、worker-independent seed、shot order、microbatch | 別版の RNG semantics を仮定しない。適合しない adapter は可変 microbatch 対象外 |
| SER-01 | P04 / serial | 四 arms で同じ IDs/input/truth、共通 fields、metadata | 直接 native call の結果と同じ shot ごとに比較 |
| STA-01 | P04 / statistics | count の加法性、batch 境界、zero errors、nonconvergence | 分母は全評価 shots。runtime failure を科学的 failure row として捏造しない |
| WRK-01 | P05 / workers | spawn、1/2 workers、factory、native object の worker 内生成 | process 経路での import/pickle 問題を実際に通して検出 |
| WRK-02 | P05 / equivalence | serial/fixed/adaptive task、完了順序、許可した microbatch | timing/layout を除いた IDs、predictions、weights、required metadata が一致 |
| TUN-01 | P05 / controller | 初期 calibration、時間feedback、更新幅、最後の task、1-shot straggler | 残り shots がある場合 task size>=1。iteration budget 等は変更しない |
| RES-01 | P05 / resources | affinity/quota/memory discovery、unknown case、override | host 全資源を割当と誤認しない。明示値の矛盾を無言修正しない |
| MEM-01 | P05 / admission | 結果 bytes 予約、ownership 移管、slow consumer、native scratch | 予約+buffer が設定を超えて蓄積しない。queue 満杯で待ち合う deadlock を作らない |
| STO-01 | P06 / codec/schema | typed arrays、schema、静的 metadata、IDs の round trip | arbitrary object/pickle に依存せず再読込可能 |
| STO-02 | P06 / writer | coalescing、複数 row groups、schema 単位 segments | atom/task ごとの file を作らない。Parquet の write 間 coalescing を仮定しない |
| TXN-01 | P06 / commit | data/checksum/manifest、同期、孤立 segment、out-of-order coverage | manifest が参照する完全な範囲だけ committed |
| TXN-02 | P06 / duplicate/retry | 同一 delivery 再送、矛盾 payload、case 単位不足範囲 | exactly-once 集計。新 shot を引いて retry しない |
| RSM-01 | P06 / resume | 各 crash point、worker 数/task policy 変更、科学的設定不一致 | 再開後の全範囲に欠落・重複がなく、矛盾した run を混ぜない |
| CMP-01 | P06 / compaction | bounded read/write、中断、通常 commit との同時進行、generation/GC | single coordinator が最新 manifest へ直列 publish。新 data の lost update と早期削除を防ぐ |
| API-01 | P07 / public API | Python API/CLI/shell の同値、reader、external factory | private API や Sinter subclass を client に要求しない |
| PKG-02 | P07 / external client | wheel を source tree 外で利用、spawn と metadata 読出し | repo CWD、editable path、PYTHONPATH による見かけの成功を排除 |
| LEG-01 | P07 / regression | 影響した legacy imports/scripts/tests | unrelated draft の破棄や broad deprecation を実装完了条件にしない |
| FIG-01 | P07/P08 / analysis | raw counts、binomial interval、parity normalization、zero errors | synthetic counts の独立計算と照合。fabricated epsilon を使わない |
| RUN-01 | P08 / full smoke | 12×10,000 有効 inputs、48×10,000 decoder rows | 全 case の ID 集合が `0..9999`。欠落、duplicate、discard、early stop なし |
| FIG-02 | P08 / rsmf output | 4 panels、各3distancecurves、各4p点、CI、PDF/PNG | 実際の rendered figure を独立 reviewer が data table と照合 |

## 3. Phase ごとの command 案

以下は実装していく test layout に対応する command 案である。親は実在する command を実行し、その exit code を保存する。記載例をそのまま「実行済み」と転記しない。失敗を `|| true` で成功へ変換しない。

### P00

```bash
git status --short
git remote -v
git branch --show-current
git rev-parse HEAD
conda env list --json
conda run --no-capture-output -n qec-decoder-sim python --version
conda run --no-capture-output -n qec-decoder-sim python -m pip check
```

package versions/native source identity の取得、既存 test baseline、rsmf PDF 生成についても実際の command と成果物を記録する。既存 tests の command は初期 inventory に基づいて決める。

### P01–P06

```bash
PYTHONPATH="$PWD/src" conda run --no-capture-output -n qec-decoder-sim python -m pytest tests/benchmark/test_models.py tests/benchmark/test_config.py tests/benchmark/test_packaging.py -q -rs
PYTHONPATH="$PWD/src" conda run --no-capture-output -n qec-decoder-sim python -m pytest tests/benchmark/test_stim_surface.py tests/benchmark/test_dem.py tests/benchmark/test_sampling.py -q -rs
PYTHONPATH="$PWD/src" conda run --no-capture-output -n qec-decoder-sim python -m pytest tests/benchmark/test_pymatching_native.py tests/benchmark/test_relay_native.py -q -rs
PYTHONPATH="$PWD/src" conda run --no-capture-output -n qec-decoder-sim python -m pytest tests/benchmark/test_serial.py tests/benchmark/test_statistics.py -q -rs
PYTHONPATH="$PWD/src" conda run --no-capture-output -n qec-decoder-sim python -m pytest tests/benchmark/test_workers.py tests/benchmark/test_tuning.py tests/benchmark/test_resources.py -q -rs
PYTHONPATH="$PWD/src" conda run --no-capture-output -n qec-decoder-sim python -m pytest tests/benchmark/test_storage.py tests/benchmark/test_resume.py tests/benchmark/test_compaction.py -q -rs
```

上から順に P01–P06 の対象である。これらは別々の command として終了 code を取得する。phase の変更が先行 module に影響する場合は、対応する前段の test も再実行する。

### P07

```bash
conda run --no-capture-output -n qec-decoder-sim python -m build
PYTHONPATH="$PWD/src" conda run --no-capture-output -n qec-decoder-sim python -m pytest tests/benchmark -q -rs
conda run --no-capture-output -n qec-decoder-sim ruff check src/qec_decoder_sim/benchmark tests/benchmark examples/surface_memory_z
```

追加で wheel installation と source tree 外の external-client command、CLI/shell の smoke、影響した legacy tests を実行する。上の source-test command から external-client subprocess を起動する場合も、子 process の環境から `PYTHONPATH` を取り除く。wheel を確認する test は、実際に import された package path と installed distribution 情報を evidence に残し、共有環境の editable install を読んでいないことを確認する。

### P08

```bash
conda run --no-capture-output -n qec-decoder-sim bash examples/surface_memory_z/run.sh examples/surface_memory_z/baseline_10k.yaml
conda run --no-capture-output -n qec-decoder-sim python examples/surface_memory_z/analyze.py --run-dir RUN_DIRECTORY --output-dir FIGURE_DIRECTORY
```

`RUN_DIRECTORY` と `FIGURE_DIRECTORY` は実在する path に置き換える。counts/coverage の機械検証 command を `analyze.py` または独立 verifier に実装し、figure を作れたという事実だけで RUN-01 を通さない。

## 4. 科学的 fixtures と期待値

### Circuit / detector counts

| d=rounds | Full detectors | Z detectors | X detectors | Observables |
|---:|---:|---:|---:|---:|
| 5 | 120 | 72 | 48 | 1 |
| 7 | 336 | 192 | 144 | 1 |
| 9 | 720 | 400 | 320 | 1 |

この式と表は今回の奇数距離に対するものとする。全12点で strict DEM 構築を確認し、detector 分類は少なくとも上の全距離で確認する。noiseless/reference case、logical-only error、重複する投影 signature の小さい人工例も用意する。

Z projection の独立 oracle は、同一 measurement records を full circuit と annotation-filtered circuit の `compile_m2d_converter()` へ渡した結果である。full detector array の選択列と Z-view detector array、両 observable array が厳密に一致することを確認する。

同一 signature を持つ独立 error terms は

\[
p_{\mathrm{odd}}=\frac{1-\prod_j(1-2p_j)}2
\]

で統合される。probability comparison は根拠のある floating-point tolerance を使い、bit array の不一致を数値 tolerance で隠さない。

### Native agreement

PyMatching は graph の endpoint、boundary、fault IDs、元の weight を oracle にする。推定 observable は最終 edge set の fault-ID XOR、correction weight は同じ edge set の元の graph weight 和である。correlated objective と prior sum が異なる fixture を含め、単にゼロ syndrome で一致したことだけを証拠にしない。

Relay は native final error vector を oracle とし、H parity、O parity、prior LLR sum を独立に計算する。metadata は native `success` と iteration 値を比較する。停止条件・iteration budget を変える test fixture は本番 config と区別し、本番 outcome を見て設定を調整しない。

scientific arrays の比較は bool/int に exact equality、float64 weight に計算順序を踏まえた明記済み tolerance を使う。worker completion order、timing、RSS、file boundary は等値比較の対象にしない。

## 5. Runtime / storage fault matrix

| Injection | 必須 invariant |
|---|---|
| decoder が一部 shots だけ遅い | その shot を分母から落とさず、未完了 identity を保持する |
| native call が target task time を超える | task size を0にしない。科学的 iteration limit を黙って短縮しない |
| writer が decoder より遅い | admission が停止し、予約済み results を受け取る領域が残る |
| variable-width metadata が見積りより増える | schema/request の byte limit と bounded flush で扱い、無制限 queue に逃がさない |
| worker が decode 中に crash | 同じ sample/case/shot 範囲を retry。新 sample に置換しない |
| 同じ result が二度届く | committed counts と rows が増えない |
| 同じ identity に異なる result | conflict として拒否し、一方を黙って採用しない |
| segment close 前に停止 | partial segment を通常の completed file とみなさない |
| segment publish 後、manifest publish 前に停止 | 孤立 file の存在だけで completion を増やさない |
| manifest publish 後に停止 | 参照済みの完了範囲を二重計算・二重集計しない |
| compaction と通常 commit が並行 | single coordinator が最新 generation へ直列化し、新規 segment を失わない |
| compaction の途中で停止 | 旧 generation が読め、新 generation の成立前に旧 data を消さない |
| scientific spec 不一致の resume | 明示的に拒否するか新 run にする |
| worker/task/storage tuning だけを変更 | 同じ sampling identity と科学的結果で再開できる |

fault tests は制御された test sink/decoder で必要な状態を再現し、代表的な実 native case で接続を確認する。試験用 mock を最終 native validation の代用にしない。

## 6. 最終 10,000-shot smoke の集計規約

各 `(d,p,decoder,mode)` で有効 shot 数は `N=10000`。physical sample-set は12、decoder case は48であり、全caseの `shot_id` は `0..9999`。有効 physical inputs は120,000、decoder rows は480,000となる。sampling block の末尾余剰はこれらに含めない。

`k` は predicted observable と actual observable の mismatch 数とする。Relay nonconvergence は独立して数え、未収束 shot も N に含める。追加の `logical_mismatch OR nonconvergence` 指標を出す場合は別名にし、主図の LER と交換しない。

二項 confidence interval の既定は **two-sided 95% Clopper–Pearson interval** とする。`a=0.05`、Beta 分布の quantile を `Q_Beta` として

\[
p_{\mathrm{lo}}=
\begin{cases}
0 & k=0,\\
Q_{\mathrm{Beta}(k,N-k+1)}(a/2) & k>0,
\end{cases}
\]

\[
p_{\mathrm{hi}}=
\begin{cases}
1 & k=N,\\
Q_{\mathrm{Beta}(k+1,N-k)}(1-a/2) & k<N.
\end{cases}
\]

raw `k,N,p_L,p_lo,p_hi` は変換前に保存する。今回の単一 observable の per-round 表示は

\[
f_r(p)=\frac{1-(1-2p)^{1/r}}2,\qquad r=d
\]

で、独立・同一確率の round ごとの logical flip を仮定する effective quantity である。小さい p の数値安定性には `-0.5 * expm1(log1p(-2*p) / r)` を使用できる。`p=0.5` は境界値 `0.5` として扱う。

通常の `0<=p_lo<=p_L<=p_hi<=0.5` では区間両端も同じ f_r で変換する。p_L が0.5を超える場合は、この低-error branch の per-round metric を定義済みとして扱わず、raw probability を報告して解析 gate の調査対象とする。区間上端が0.5を超える場合も、interval 全体が変換の有効範囲に収まらないため raw interval と理由を保存し、その interval を per-round scale へ変換・表示しない。上端を0.5へ切り詰めたり、架空の実数値で処理したりしない。詳細は [SMOKE_AND_FIGURE.md](SMOKE_AND_FIGURE.md) と一致させる。

`k=0` のときは `p_L=0` のまま保存する。log plot には変換後の区間上端に upper-limit marker を置き、通常の非ゼロ point estimate と区別する。`k=0` で two-sided 95% Clopper–Pearson 上端は `1-(0.025)^(1/N)` であり、one-sided 95% 上端と混ぜない。zero-error point を消したり、epsilon/`1/N` で置換したりしない。

この10,000-shot smoke の全条件を完了したら、その範囲の誤差と上限を報告する。高精度の閾値推定や全条件での decoder superiority の実証を gate に追加しない。誤りが観測されるまで sampling を増やさない。

## 7. Figure / handoff の確認

- rsmf を使用した PDF と確認用 PNG が実際に生成され、読める。
- panel は2行2列で、上段 PyMatching、下段 Relay-BP、左列 xyz、右列 z_only。
- 各 panel に d=5,7,9 の3curvesがあり、p=0.0008,0.001,0.002,0.003 の4点に対応する。
- 色と distance の対応を全 panels で統一し、軸に physical p と effective per-round LER を明示する。
- plot points、error bars/upper limits が summary table と一致する。
- caption/metadata に rounds=d、noise recipe、10,000 shots/point、CI、per-round conversion、source/run identity を記録する。
- independent reviewer が実際の rendered figure を確認し、data と表示の対応を確認する。serial fallback では親が同内容を self-review し、独立 review は `NOT_RUN` と記録する。
- 親は全 phase の evidence と公開 commit を確認し、追跡する [STATUS.md](../../STATUS.md) を `AWAITING_USER_REVIEW` にする。
- ユーザーの明示的な確認が来る前に、agent が user acceptance を記録しない。

## 8. 一次資料

- [Stim Python API](https://github.com/quantumlib/Stim/blob/main/doc/python_api_reference_vDev.md)
- [Stim DEM format](https://github.com/quantumlib/Stim/blob/main/doc/file_format_dem_detector_error_model.md)
- [Sinter API：shot_error_rate_to_piece_error_rate](https://github.com/quantumlib/Stim/blob/main/doc/sinter_api.md)
- [SciPy BinomTestResult.proportion_ci](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats._result_classes.BinomTestResult.proportion_ci.html)
- [PyArrow ParquetWriter](https://arrow.apache.org/docs/python/generated/pyarrow.parquet.ParquetWriter.html)
- [PyArrow write_dataset](https://arrow.apache.org/docs/python/generated/pyarrow.dataset.write_dataset.html)
- [rsmf documentation](https://rsmf.readthedocs.io/en/latest/)

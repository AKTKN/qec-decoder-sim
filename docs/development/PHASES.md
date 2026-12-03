# 実装 phase と公開 gate

この文書は `qec-decoder-sim` の benchmark platform を実装する親 agent の進行規約である。設計の正本は `docs/architecture/benchmark_platform_v1_design.md`、検証項目は [TEST_MATRIX.md](TEST_MATRIX.md)、現在の進捗と次の操作は [STATUS.md](../../STATUS.md) に記録する。本書に記載した新 API、test path、実行 command は実装対象であり、既に存在・成功しているとは扱わない。

## 1. 進行・委譲・公開の規則

各 phase は `実装 → 独立 review → 対象検証 → commit → push → remote 確認` の順で完了する。親は成功後に次へ進み、通常の実装判断や既に指示された phase ごとの commit/push のために再承認を求めない。認証、利用できない資源、解決できない仕様矛盾などの実際の blocker がある場合は、完了済み作業と blocker を具体化して記録する。

親は phase の責任者、統合者、唯一の公開主体とする。子・孫は狭い作業範囲を担当できるが、共有 Conda 環境の変更、複数作業の統合、phase commit、push は親が管理する。子に追加委譲させる場合も、編集する file の所有者、依存する interface、完了条件、報告先を明示する。利用可能な同時実行 slot 内で実装と独立 review を並行化し、同じ file を複数 agent に同時編集させない。

各 module に意味のある unit test を追加する。独立 reviewer は、実装をそのまま写した期待値だけでなく、数式、native output、固定した fixture、故障時の invariant に照らして確認する。必要な native integration test を mock や skip で代替しない。計測と review が十分な phase では任意の追加テストを続けず、公開 gate へ進む。

delegation が利用できない場合は [CODEX_SETUP.md](CODEX_SETUP.md) の serial fallback を適用する。親が実装と self-review を順次行い、必須の機械的検証を満たした phase は、制約を記録して公開・継続できる。ただし review evidence は `self-review` とし、独立 review は `未実施` のまま記録する。親の役割切替を別 agent による独立 review と呼ばず、独立 review の gate が通過したとは記録しない。この制約は最終 handoff にも残し、user acceptance を代行しない。

各 gate が要求するのはその phase が所有する機能と、影響した既存機能の検証である。例えば P01 で未実装の parallel runtime や最終 CLI の完成を要求しない。将来 phase の機能が存在しないことを理由に、現在の phase を停止しない。

### Evidence と公開

phase ごとに、親が次の情報を記録する。実行しなかった command を成功例として記載しない。

- 実際の command、working directory、環境名、終了 code、実行時刻。
- passed / failed / skipped の件数と、skip した test 名・理由。必須 native test の skip は gate 未達とする。
- 検証対象の source・tests・config・lockfile の code identity。未 commit の変更には対象 file の hash manifest 等を使い、既存 HEAD だけで識別しない。
- review の指摘と解消内容、残る制約、計測した資源使用量。
- 公開した commit SHA、remote、branch、remote で確認した SHA。

親は対象 writer agent を停止または編集完了状態にしてから検証する。検証後に code identity が変化した場合は、影響した検証を実行し直す。compact な phase evidence と状態は追跡するが、全 test log、大きい benchmark data、temporary cache を無差別に git へ追加しない。stage する file を明示し、staged diff と `git diff --check` を確認する。push 後に対象 remote branch の SHA が意図した commit と一致することを確認してから、phase を公開済みにする。

## 2. Phase 一覧と依存関係

| Phase | 実装範囲 | 主な担当 | 必要な先行 gate |
|---|---|---|---|
| P00 | repository / environment bootstrap | 親、現状監査の子 | なし |
| P01 | contracts、config、packaging cleanup | contracts 子、config 子、reviewer | P00 |
| P02 | Stim views、DEM、sampling identity | provider 子、科学的検証の子 | P01 |
| P03 | PyMatching / Relay native adapters | decoder ごとの子、native reviewer | P01。P02 と並行可能 |
| P04 | serial execution、基本統計 | executor 子、統計・test 子 | P02、P03 |
| P05 | adaptive worker runtime | scheduler 子、resource/tuning 子、reviewer | P04 |
| P06 | storage、resume、compaction | storage 子、failure-injection 子 | P05 |
| P07 | public API、CLI、外部 example、全体 integration、RC freeze | integration 子、docs 子、親 | P06 |
| P08 | 固定 10,000-shot smoke、rsmf figure、user review | experiment 子、analysis 子、独立 reviewer、親 | P07 |

P02 と P03 の実装を並行させる場合、P01 の interface を固定し、親が両方の変更を review した順に統合する。子が独自に共有 interface を変更して依存関係を隠さない。

## P00 — Repository / environment bootstrap

### 作業

最初に対象 repository、remote、branch、HEAD、tracked/untracked changes、既存 instructions、既存環境を読み取る。事前調査では `cea5670142301cf832a17da05586929034068dd0` を base とするローカル branch と未追跡の benchmark/catalog 草案が観測されたが、実行開始時の状態を優先し、この commit への巻き戻しを要求しない。

dirty な user file と過去の試作を一覧化し、所有者と用途が不明な変更を保持する。必要なら隔離した worktree と読み取り用の snapshot を用意する。`git add -A`、`git clean`、`reset --hard` を初期化の手段にしない。旧 trial は参考資料であり、現行契約に適合した完成実装とは扱わない。catalog 草案を今回の core に組み込まない。

README に現状と実装予定、設計・進行文書への入口を整備し、既存 folder/entry point の責務と移行対象を inventory として記録する。source を大規模に移動・削除する前に public import と既存 test の依存を調べる。P00 では設計・作業環境の準備を行い、production refactor は P01 以降の各 gate に従う。

Conda 環境名は **`qec-decoder-sim`** とする。同名環境がある場合は内容を確認して利用し、削除・再作成を既定にしない。環境定義と dependency lock を作り、Python、Stim、PyMatching、Relay の source revision、build toolchain、PyArrow、test tools、rsmf と描画依存を確認する。native source の調査で使用した版と、実際にインストールされた版が一致することを確認する。

コマンドは原則として `conda run --no-capture-output -n qec-decoder-sim ...` で実行する。shell activation 状態や既存 `.venv` へ暗黙に依存しない。rsmf は import だけでなく、小さい figure を PDF まで生成して TeX/PGF の動作を確認する。figure の仮仕様は最終解析に必要な範囲で決める。

子の worktree で source tests を実行するときは [ENVIRONMENT.md](ENVIRONMENT.md) §4 に従い、`PYTHONPATH="$PWD/src"` と import-path assertion で対象 checkout を特定する。別 checkout に向いた共有 editable install の結果を、その worktree の検証として扱わない。P07 の installed-wheel external test ではこの source-path 指定を引き継がず、別の検証条件を用いる。

### Gate

- 対象 repository と作業 branch が確定し、user changes と採用する草案を区別できる。
- 指定 Conda 環境で基本 Python・依存 package・native package の import と版確認を実行できる。
- native package が source build を要する場合は、その build 手順と source identity を記録する。
- 既存 test の実測 baseline を記録する。P00 で未実装の新 test を要求しない。既存 failure を隠すために test を削除・一括 skip しない。
- environment、lock、bootstrap 手順、状態記録を親が review・commit・push する。

## P01 — Contracts / config / packaging cleanup

### 作業

共通 `DecoderBatch` の `estimated_obs_value: bool[B,K]`、`correction_weight: float64[B]`、decoder-dependent typed metadata を固定する。`CorrectionWeightSpec`、metadata schema/version、prepared artifacts、sampling identity、decoder factory、result envelope の interface を定義する。真の observable は decoder 入力に含めない。

YAML schema、sweep 展開、resolved config、scientific spec と runtime policy の区別を実装する。未知 key、未対応 field、矛盾した mode/correlation 設定を早期に拒否する。`p` と `distance` は定義済み置換語として扱い、任意式を `eval` しない。相対 path は YAML 所在地に基づき解決する。

既存草案を新契約に合わせて整理し、optional imports と package discovery を確認する。core import のために `quits`、BeliefMatching、color-code dependencies を要求しない。新 package/module と必要 data が wheel に入ることを検証できる構成を作る。legacy entry point の広範な削除は行わない。

### Gate

- dataclass/protocol、dtype/shape、buffer ownership、metadata schema、config validation に unit tests がある。
- 指定値から 12 physical points と 48 decoder cases が過不足なく展開される。
- 誤った config を実験開始前に説明付きで拒否できる。
- install/build に必要な package metadata が整い、新 core を optional legacy dependencies なしで import できる。
- 未実装 provider/runtime の完成をこの gate では要求しない。

## P02 — Stim views / DEM / sampling identity

### 作業

Stim 標準 `surface_code:rotated_memory_z` を、距離 `5,7,9`、`rounds=d`、`p=0.0008,0.001,0.002,0.003`、標準四ノイズ引数をすべて `p` として生成する。raw sampling DEM は `decompose_errors=False, approximate_disjoint_errors=False, allow_gauge_detectors=False` とする。

標準 generator 専用の X/Z detector 分類、Z-only annotation view、明示的な detector map、raw DEM からの H/O/prior と artifact hash を実装する。X-type `DETECTOR` 注釈以外の物理 gate/noise/measurement/reset/observable は変更しない。detector support が消えても observable が残る error term は保持する。

v1 seed scheme の固定 sampling block を 256 shots とする。block ごとの独立 seed、常に同じ sample call size、最後の block の有効 prefix を定義する。task の aggregate/slice が入力を変えないようにする。真の error-mechanism array は通常取得しない。

### Gate

- 全 12 点で strict raw/decomposed DEM を生成できる。
- detector counts、basis、measurement replay による Z projection を確認する。
- raw DEM projection と Z-view circuit DEM の同値性、logical-only error の保持に独立 test がある。
- 同じ sample identity で task の分割・統合・順序を変えても入力 bit が一致する。
- circuit sampler と DEM sampler の同 seed が同 shot を返すことは要求しない。

## P03 — Native adapters

### 作業

PyMatching は native correlated matching を使用する。構築時と decode 時の correlation 設定を一致させる。最終 edge set を一度取得し、同じ edge set から observable fault-ID XOR と復号前の merged graph edge weight の和を計算する。相関後の native objective を共通 `correction_weight` として返さない。

Relay は pinned native detailed API から同じ推定 vector を取得し、`O @ e_hat mod 2` と prior LLR の内積を計算する。iterations と converged は decoder-dependent metadata とする。`converged` と native success/syndrome consistency の意味、全 stage 未収束時の候補、iteration の集計範囲を source と実測で確認する。固定名 logging file を metadata 取得経路にしない。

外部 package の内部変更が本当に必要な場合だけ fork を作る。wrapper、公開 API、既存 source pin で要件を満たせる場合は fork しない。fork 変更は最小 patch、native tests、upstream base と fork commit を記録し、親が公開確認した immutable revision に main package を pin する。

### Gate

- 実際の PyMatching と Relay の native integration tests が実行され、必須項目に skip がない。
- native output と adapter output が一致し、同じ最終 correction から二つの共通 field が得られる。
- 非ゼロ syndrome、boundary edge、correlation、Relay 未収束を含む meaningful fixtures を使う。
- weight の variable domain と probability source が静的 descriptor と artifact で特定できる。
- Relay の shot 順序・batch 分割の再現性を pinned 実装で確認する。確認できない adapter に自動 microbatch 変更を許可しない。

## P04 — Serial execution / statistics

### 作業

同じ sampled input を四つの decoder/mode に渡す serial reference path を作る。shot identity、typed result validation、framework envelope、基本集計を実装する。この phase は小さい in-memory/reference sink を使ってよく、P06 の永続 storage 完成を要求しない。

基本集計は各 case の総 shots、observable mismatch 数、Relay nonconvergence 数を保持する。未収束 shot を分母から除外しない。logical mismatch と runtime failure を混同せず、例外に架空の prediction を割り当てない。run-level では per-round rate へ暗黙変換しない。

### Gate

- 小さい実際の native 実験で全四条件を実行し、ID・actual observable の共有と metadata を確認する。
- 直接 native calls と serial path の scientific output が一致する。
- 集計が batch 境界に依存せず、zero errors、nonconvergence、複数 observable の shape を正しく扱う。
- decoder が真の observable を受け取らないことを独立 test/review で確認する。

## P05 — Adaptive worker runtime

### 作業

`spawn` による worker、factory の worker 内構築、bounded submit、動的な task shots、microbatch、resource discovery、calibration、byte accounting を実装する。native object を pickle して送らない。親以外で共有環境を変更しない。

固定 sampling block と可変 execution task を区別する。1 shot が目標時間を超えても task size を 0 にせず、decoder の科学的パラメータを変更しない。`workers=auto` は CPU allocation、memory、model 常駐量を考慮し、制御理由と resolved policy を記録する。

この段階では P06 に渡す sink interface と bounded test sink を用いてよい。input/result cache、native scratch、IPC と writer 所有 buffer を含めて accounting し、遅い consumer に backpressure を伝える。

### Gate

- serial、1/2 workers、異なる task slice/aggregate、許可した microbatch で scientific output が一致する。
- slow consumer、重い一部 shots、幅の異なる metadata に対して queue の byte 上限を守る。
- native peak RSS の代表ケース計測を行い、Python-visible bytes だけを RSS の厳密上限と主張しない。
- worker crash と未収束を区別し、再試行は同じ sample/case/shot identity を維持する。
- execution controller と resource discovery に deterministic unit tests がある。

## P06 — Storage / resume / compaction

### 作業

typed Parquet storage、bounded coalescer、schema 単位の segments、reader、progress manifest、resume、compaction を実装する。sampling block、microbatch、task ごとの temporary file は作らない。

commit coverage は `(sample_set_id, decoder_case_id, shot range)` で保持する。native result の到着だけでは committed としない。data、checksum、manifest の公開を親の単一 coordinator で直列化し、通常 writer と compactor の lost update を防ぐ。対応 filesystem の同期保証に従い、close/rename と durable commit を区別する。

同じ result の再送は二重集計せず、同じ identity に矛盾する payload が来たら拒否する。node-local cache は durable checkpoint と区別し、closed segment が存在するだけで完了としない。compaction は bounded streaming で行い、新 generation の公開前に旧 data を削除しない。

### Gate

- round trip で array、schema、ID、静的 metadata が保持される。
- out-of-order、duplicate delivery、crash point、未 commit segment、設定不一致 resume を検証する。
- worker/実験再開後に欠落・重複なく同じ scientific result に到達する。
- compaction 中断、通常 commit との競合、manifest generation、旧 segment 回収に tests がある。
- task 数に比例する file 作成がなく、遅い writer と短い checkpoint 間隔でも memory/file policy を確認できる。

## P07 — Public integration / release-candidate freeze

### 作業

public Python API、YAML、CLI、shell example、外部 analysis package の最小 fixture を完成させる。CLI、内部 example、外部利用が同じ API を通る。source tree 外から install 済み wheel を利用し、repository の current directory や `PYTHONPATH` に依存しないことを確認する。

external-client subprocess は親の `PYTHONPATH` を明示的に除去し、source checkout を指す `sys.path`、editable-install path、test fixture の path injection も混入させない。実際に import した package の絶対 path と installed distribution 情報を確認し、built wheel の内容を検証したことを記録する。通常の worktree source tests とこの installed-wheel test は別の証拠として扱う。

通常 YAML は実験条件と CPU budget を中心にし、task shots、microbatch、in-flight、writer buffer、row group、segment、cache 集約は auto を既定とする。高度な override は明示値を尊重し、不可能な値を黙って変更しない。

最終 `baseline_10k.yaml` を用意する。12 点すべてで `shots_per_point: 10000`、四つの decoder/mode、固定した Relay setup、dependency pins、sample seed を記録する。公開 API、metadata 意味、weight domain、auto policy、resume と legacy の役割を docs に反映する。

### Gate

- 必須 native integration を含む対象 test suite、legacy regression、packaging、external-client integration が実行済みである。
- 実際の shell command と小さい YAML で全四条件を完走し、保存後 reader から全 metadata を取得できる。
- 外部 fixture は Sinter class の作成や private API 利用を要求しない。
- rsmf analysis の metric・CI・zero-error 表示を synthetic counts で検証できる。
- 親と独立 reviewer が release candidate を確認し、コード、lock、最終 config を commit/push する。serial fallback の場合は第1節の規約に従い、self-review と独立 review 未実施を記録して継続する。実験開始前に code identity を freeze する。

## P08 — Exact 10,000-shot smoke / rsmf / user review

### 実行

P07 の公開済み release candidate から、通常利用と同じ shell/API 経路で最終実験を行う。実装する command interface の例は次のとおりである。実際の file 名や option が変更された場合は docs と evidence を一致させる。

```bash
conda run --no-capture-output -n qec-decoder-sim bash examples/surface_memory_z/run.sh examples/surface_memory_z/baseline_10k.yaml
```

最終条件は 12 physical points、各点 10,000 有効 shots、同じ入力を四つの arms で評価する。合計は **120,000 有効 physical shots、480,000 decoder rows** である。各 case の shot ID は厳密に `0..9999` とする。256-shot block の余剰 prefix 外を分母や decoder row に含めない。

エラー数による早期停止、未収束の除外、速く終了した shots だけでの終了、zero-error 点をなくすための追加 sampling は行わない。runtime failure は retry または明示的な未完了として扱い、全条件が完了するまで gate を通さない。source・decoder・科学的 config の修正が必要なら該当 phase の検証へ戻り、revision と run identity を更新する。異なる科学的 revision の結果を無検証で混ぜない。

### 集計と figure

各 case の raw counts `errors=k`、`shots=N` と `p_L=k/N` を保存する。単一 observable の per-round 表示は、独立・同一確率の round ごとの論理 flip を仮定した effective rate として

\[
q_L=\frac{1-(1-2p_L)^{1/d}}{2}
\]

を使用する。この変換は解析層で行い、caption と metadata に仮定と規約を記録する。既存 legacy の別式を説明なく流用しない。二項区間を `p_L` に対して求め、その endpoints を同じ単調変換で per-round 表示に移す。zero-error 点は上限表示にし、任意の epsilon や `1/N` の架空値へ置換しない。具体的な CI と特殊な範囲の扱いは [TEST_MATRIX.md](TEST_MATRIX.md) に従う。

rsmf を実際に使い、**4 panels：行が PyMatching / Relay-BP、列が xyz / z_only、各 panel に d=5,7,9 の 3 curves** とする。横軸は physical error probability `p`、縦軸は effective logical error probability per round。各 curve は四つの `p` 値を持つ。PDF と確認用 PNG、生成 script、summary CSV/JSON、figure に使った数値を残す。

```bash
conda run --no-capture-output -n qec-decoder-sim python examples/surface_memory_z/analyze.py --run-dir RUN_DIRECTORY --output-dir FIGURE_DIRECTORY
```

`RUN_DIRECTORY` と `FIGURE_DIRECTORY` は実際の path に置き換え、その実コマンドを記録する。`analyze.py` は実装する interface 例であり、現時点での存在を意味しない。

### Gate と終了状態

- 全 48 cases の ID coverage、各 10,000 rows、四 arms の入力共有、metadata completeness を機械的に検証する。
- independent reviewer が raw counts、CI、変換、plot 点、legend、panel 対応を照合し、実際の PNG/PDF を確認する。serial fallback では親が同じ内容を self-review し、独立確認は未実施であることを evidence と handoff に残す。
- 親が再実行手順、実験 manifest、compact summary、figure、validation evidence を整理し、対象 file を選んで commit/push する。
- [STATUS.md](../../STATUS.md) を **`AWAITING_USER_REVIEW`** にする。最終 commit を user が確認できるように、実行 revision と handoff revision を区別して報告する。
- ユーザーへ成果と確認対象を提示する。agent は `ACCEPTED`、`USER_APPROVED` 等の受け入れ状態を自動で記録しない。ユーザー自身の明示的な確認があるまで受け入れは未完了である。

## 3. 解析規約の一次資料

- [Stim / Sinter API：shot-to-piece error-rate conversion](https://github.com/quantumlib/Stim/blob/main/doc/sinter_api.md)
- [Stim Python API：DEM sampler と seed の条件](https://github.com/quantumlib/Stim/blob/main/doc/python_api_reference_vDev.md)
- [rsmf documentation](https://rsmf.readthedocs.io/en/latest/)
- [rsmf package：PGF / TeX requirements](https://pypi.org/project/rsmf/)

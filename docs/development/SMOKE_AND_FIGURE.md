# 固定予算 smoke experiment と作図の受入条件

この文書は将来実装する benchmark CLI、shell entry point、解析 example の受入条件である。これらの production entry point が既に存在するとは仮定しない。実装担当は本仕様を満たすコマンドを作成し、実行した command、resolved YAML、Git revision と結果を報告する。まず [ENVIRONMENT.md](ENVIRONMENT.md) の環境・native adapter・rsmf 描画検証を通過させる。

## 1. 実験条件と shot budget

Stim `surface_code:rotated_memory_z` を用い、`distance ∈ {5,7,9}`、`rounds = distance`、`p ∈ {0.0008,0.001,0.002,0.003}` とする。次の四つの generator 引数をすべて同じ `p` に設定する。

```text
after_clifford_depolarization = p
before_round_data_depolarization = p
before_measure_flip_probability = p
after_reset_flip_probability = p
```

generator 名、四つの値、Stim version、完全な circuit text/hash、sampling 用 raw DEM、各 decoder 用 DEM と detector projection map を保存する。「uniform circuit-level」という名称だけを実験定義にしない。一次資料は [Stim Python API](https://github.com/quantumlib/Stim/blob/main/doc/python_api_reference_vDev.md) の `Circuit.generated`。

各物理条件 `(d,p)` に対して **10,000 個の unique valid scientific shot IDs** を固定し、同じ IDs に対応する sample と truth を四つの decoder arms に使用する。`z_only` は同じ physical samples から detector を投影し、別の独立 sampling を行わない。

固定長 256-shot sampling blocks を用いる場合、各条件で `40 × 256 = 10,240` samples を生成してよい。最後の 240 samples は padding とし、valid scientific shot IDs、保存する評価行、分母には含めない。retry や cache eviction に伴い、同じ block seed、model、sampling block layout、Stim version から決定論的に再生成することも許容する。sampling 呼び出し回数や生成した padding を scientific shot 数と同一視せず、同じ valid ID を二重加算しない。

| 数量 | 固定値 |
| --- | ---: |
| 物理条件 | 3 distances × 4 probabilities = 12 |
| 物理条件あたりの unique valid scientific shots | 10,000 |
| unique valid scientific shots 総数 | 120,000 |
| decoder arms | PyMatching / Relay-BP × xyz / z_only = 4 |
| 各 arm・各物理条件の評価 shots | 10,000 |
| 保存する per-shot decoder results 総数 | 480,000 |
| 集計 case rows | 48 |

10,000 は各条件の valid scientific shots の固定数であり、failure が少ないことや confidence interval が広いことを理由に自動増量しない。error-count stopping を使用しない。途中で中断した run は未完了とし、再開時に既存 sample IDs を利用して不足する評価行だけを完了する。重複 shot の加算を防ぎ、48 cases すべてが `n=10,000` を満たすまで完了扱いにしない。

runtime calibration に production samples の prefix を使用する場合、その sample を再利用または同じ条件で再生成し、production count に一度だけ含める。別 pilot を使用する設計なら、production と異なる namespace で明示して pilot 数を別記する。いずれも難しい shot を除外したり、本体の 120,000 unique valid scientific shots を増やしたりしない。

## 2. Decoder と出力

PyMatching の xyz arm は X/Z 両 detector を含む decomposed DEM と native correlation を使用する。z_only arm は Z detector のみを含む対応する model を使用する。Relay は対応する raw mechanism representation から sparse matrix と prior vector を構築する。各 representation と変換手順を記録する。

Relay の最初の preset は F64、upstream native defaults、固定 seed、`logging=False` とする。設定を省略したまま provenance を失わず、resolved manifest に具体値を保存する。確認した基準値は `alpha=None`、`alpha_iteration_scaling_factor=1.0`、`gamma0=0.1`、`pre_iter=80`、`num_sets=300`、`set_max_iter=60`、`gamma_dist_interval=(-0.24,0.66)`、`explicit_gammas=None`、`stop_nconv=1`、`stopping_criterion="nconv"`、`seed=0`。これは最適化済み設定を意味しない。native detailed microbatch は小さく開始し、初期候補 32 を含む安全な calibration に従う。変更できるのは resource/execution 設定であり、decoder の科学的 preset と shot budget は固定する。

全 per-shot result に共通 field `estimated_obs_value` と `correction_weight` を保存し、後者は各 decoder representation の original prior LLR cost とする。Relay の追加 metadata は `relay_bp.iterations` と `relay_bp.converged`。truth、sample ID、decoder/model identity と結合できるようにする。full posterior や推定 error vector の永続化は今回の default output に含めないが、cost と observable の正しさは adapter の小規模 contract test で検証する。

logical failure は、一つの Z logical observable について `estimated_obs_value != true_obs_value` で定義する。Relay の非収束は別の観測量であり、非収束 shot も論理誤り率の分母に含める。native call の exception や欠落 result を暗黙に discard しない。そうした case は完了していないことを明示し、原因を解消して同じ sample ID を処理する。

## 3. Logical error per round の定義

各 case の生の集計値を試行数 `n` と logical mismatches `k` とし、memory experiment 全体の推定論理誤り率を `P = k/n` とする。主図に使う per-round 表示値は、独立かつ同じ確率 `q` の logical toggle が `T=d` rounds 起きるモデル

\[
P=\frac{1-(1-2q)^T}{2}
\]

を反転した

\[
q(P,T)=\frac{1-(1-2P)^{1/T}}{2},\qquad 0\leq P\leq\tfrac12
\]

とする。これは当該モデルでの exact inverse であり、finite memory experiment の endpoint error がこのモデルに厳密に従うことを実証する操作ではない。caption に使用した規約と `T=d` を明記する。`P/T` は小誤り率での一次近似または単なる duration normalization として区別する。`1-(1-P)^(1/T)` はこの parity model の変換ではない。

この規約は `sinter.shot_error_rate_to_piece_error_rate(P, pieces=T, values=1)` と整合させる。Sinter の並列実行を使用する必要はない。小さい `P` では `-0.5 * expm1(log1p(-2*P)/T)`、`P=0.5` では `0.5` として安定に計算できる。`P>0.5` は黙って clamp せず、model-domain 外として raw memory rate を報告する。

一次資料: [Sinter API: shot_error_rate_to_piece_error_rate](https://github.com/quantumlib/Stim/blob/main/doc/sinter_api.md)、[Sinter plot conventions](https://github.com/quantumlib/Stim/blob/main/doc/sinter_command_line.md)。

## 4. Confidence interval と zero-failure points

各 `(k,n)` に対し、両側 95% Clopper–Pearson exact binomial interval `[P_low,P_high]` を使用する。SciPy では `scipy.stats.binomtest(k,n).proportion_ci(confidence_level=0.95, method="exact")` に対応する。区間全体が `[0,0.5]` に含まれる場合、単調な変換 `q` を両端に適用し、`[q(P_low,T),q(P_high,T)]` を図示する。上端が 0.5 を超える場合は、モデルの適用外として区間と理由を raw scale で保存し、黙って切り詰めない。一次資料: [SciPy BinomTestResult.proportion_ci](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats._result_classes.BinomTestResult.proportion_ci.html)。

`k=0, n=10,000` の推定値は厳密に `P=0`、変換後も `q=0`。この場合の上端は

\[
P_{\rm high}=1-0.025^{1/10000}\simeq 3.688199\times10^{-4}.
\]

log-scale 図では推定値に epsilon を加えず、変換した区間上端に downward upper-limit marker を表示する。caption には「両側 95% interval の上端」と記し、one-sided 95% limit と呼ばない。上限 marker を非零の観測値として扱ったり、曲線を上限 marker 経由でつないだりしない。Matplotlib の `errorbar(..., uplims=True)` 等で区別できる。[Axes.errorbar](https://matplotlib.org/stable/api/_as_gen/matplotlib.axes.Axes.errorbar.html) を参照する。

四つの arms は sample を共有するため、これらの marginal intervals を decoder 間の差の confidence interval として使用しない。今回の smoke は各 arm の rate と raw paired records を残すことを目的とする。

## 5. rsmf による四つの panel

一つの figure に 2 × 2 panels を作る。panel の割り当ては以下とし、各 panel に `d=5,7,9` の三つの曲線を表示する。

| | 左列: xyz | 右列: z_only |
| --- | --- | --- |
| 上段: PyMatching | PyMatching / xyz | PyMatching / z_only |
| 下段: Relay-BP | Relay-BP / xyz | Relay-BP / z_only |

横軸は physical error probability `p`、縦軸は上記の per-round rate `q` とする。縦軸は logarithmic、必要に応じ横軸も logarithmic にし、全 panels で range、距離ごとの色と marker、interval 表記を一致させる。各距離の四つの `p` を表示する。zero-failure 上限を含めて読める range を選ぶ。smoke の有限統計から threshold fit や低誤り率への extrapolation は行わない。

`rsmf.setup(r"\documentclass[twocolumn,10pt]{revtex4-2}")` と `formatter.figure(wide=True, aspect_ratio=...)` を使用し、Figure に対して `fig.subplots(2,2,sharex=True,sharey=True)` を呼ぶ。`aspect_ratio` は高さ / 幅。主図の label・legend を含めて PDF を実際に生成し、PNG に rasterize して視認確認する。PDF は vector output、PNG はその PDF から `pdftocairo` 等で生成する。これにより別 backend で作った異なる図を preview として提出しない。

caption には、Stim generator/version、四つの noise 引数、`rounds=d`、各 case `n=10,000`、arms 間で samples を共有したこと、decoder preset/source pin、per-round parity transform と仮定、両側 95% exact interval、zero-failure marker の意味を記す。

## 6. 提出する結果と検証

少なくとも以下を一つの smoke output directory に保存する。

- resolved config、run manifest、source/model/environment hashes、完了した command と実行ログ。
- 120,000 unique valid scientific shot IDs と truth、および再生成に必要な seed/model identity、sampling block layout、seed-scheme version に対応する sampling records。共有情報は manifest に集約でき、各行で繰り返す必要はない。full detector arrays の永続化は optional とする。
- 480,000 per-shot decoder results。padding と重複 retry は評価行に含めない。storage は bounded segments に集約し、shot/chunk ごとに file を増やさない。
- 48 行の集計 CSV。列は `distance,p,rounds,decoder,mode,n,k,memory_error_rate,memory_ci_low,memory_ci_high,per_round_rate,per_round_ci_low,per_round_ci_high,nonconverged_count` を含む。PyMatching の convergence が定義されていなければ `nonconverged_count` は null とし、観測した 0 と混同しない。
- `logical_error_per_round.pdf`、`logical_error_per_round.png`、caption、再描画できる plot source とその入力データ。
- import 元、adapter contracts、sampling の共通性、再開時の重複排除、rsmf 実描画の検証結果。

CI method、confidence level、rate transform、rsmf formatter 設定と依存 version を plot metadata に残す。raw counts は推定値や interval から逆算せず、そのまま保存する。case ごとに `n=10,000`、総 unique valid scientific shot IDs `120,000`、per-shot results `480,000`、aggregate rows `48` が成立し、figure が実際の集計から再生成できた時点を smoke 完了とする。

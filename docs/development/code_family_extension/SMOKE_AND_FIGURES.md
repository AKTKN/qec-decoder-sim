# Fixed-budget smoke experiments and figures

## 1. Experiment matrix

The phrase "same setup as the surface experiment" is resolved here as the inherited four p values,10,000 valid physical shots per point, logical Z memory, d extraction rounds, shared full samples across decoder views, original-prior costs, unchanged Relay scientific settings, and the existing automatic bounded worker/storage system. Physical noise insertion follows each newly selected source recipe.

| Experiment | Construction sweep | Rounds | Decoder | Views | Physical points | Physical shots | Result rows | Aggregate cases |
| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: |
| Superdense Z memory | d=3,5,7,9 | d | Chromobius | xyz, z_only | 16 | 160,000 | 320,000 | 32 |
| Gong BB Z memory | n=72,144; nominal d=6,12 | d | Relay-BP | xyz, z_only | 8 | 80,000 | 160,000 | 16 |
| Total required smoke | Four p values per construction | — | — | — | 24 | 240,000 | 480,000 | 48 |

Use p={0.0008,0.001,0.002,0.003}. Every physical point has valid shot IDs 0..9999. Both views use the same underlying physical shots and actual observables. Padding in a fixed sampling block is not a valid trial. The additional Relay-on-color integration preset is not included in this table and does not replace either main experiment.

Color has one observable. BB has 12 logical Z observables, all of which remain in per-shot data. Required common columns are `estimated_obs_value` and `correction_weight`. Required Relay metadata are `relay_bp.iterations` and `relay_bp.converged`. Preserve nonconverged results in the denominator and count their logical mismatches normally.

## 2. Endpoint counts

For each case let `delta[i,a]` be estimated XOR actual observable a. Store

\[
N,\qquad E_B=\sum_i 1[\delta_i\ne0],\qquad
E_a=\sum_i\delta_{i,a},\qquad
P_B=E_B/N,\quad P_a=E_a/N.
\]

Also store nonconvergence count when defined, the ordered observable identity, code n/k/nominal d, numeric rounds, p, noise profile, provider/case/view IDs, and the metric convention. Keep exact integers as the primary analysis input. Do not infer a K=12 block rate by selecting observable0, or treat the 12 correlated bits as12N independent trials.

Use logical mismatch as the main failure event. Gong's examples also contain a union-of-nonconvergence-and-logical-failure convention; that is a separate named statistic and cannot silently replace this endpoint count.

## 3. Per-round conventions

For color's single observable, preserve the accepted surface display convention:

\[
q=\frac{1-(1-2P_0)^{1/r}}2.
\]

This inverts the endpoint parity formula for identical independent round flips. Label it `logical_bit_parity_per_round`; it is an effective normalization of the finite memory experiment, whose boundary conditions are retained in the caption. Follow the existing handling for P0 or interval endpoints outside the transform's range; preserve the raw endpoint values and an explicit reason instead of clipping them.

For BB, use the Gong/IBM source convention on the all 12-observable block event:

\[
q_B=1-(1-P_B)^{1/r}.
\]

Label it `logical_block_survival_per_round`. This is the source's block-rate normalization, not the single-bit parity inversion. Use r=6/12, including the initial extraction round as specified by Gong. Do not divide by12 or use r−1. Preserve the raw block and all per-observable endpoint rates so an external analysis can choose a different explicitly defined report.

The two main figures have different declared normalizations and source-specific noise profiles. Give each its own axis label and caption rather than combining them under an ambiguous shared label.

## 4. Confidence intervals and zero failures

For an endpoint count E of N trials, use the two-sided95% Clopper–Pearson interval. For 0<E<N the lower and upper limits are the .025 quantile of Beta(E,N−E+1) and .975 quantile of Beta(E+1,N−E). At E=0 use lower0; at E=N use upper1. Apply the declared monotone normalization to valid endpoints.

For a zero observed count, keep the point estimate exactly0. On a logarithmic y axis show the transformed upper endpoint of the two-sided95% interval with an upper-limit marker; do not fabricate epsilon counts or connect a positive estimate curve through a zero pseudovalue. The upper endpoint corresponds to the chosen two-sided interval convention and must be described that way in the caption.

Compute separate intervals for each per-observable endpoint if exported. Any later pooled mean across observables needs a shared-shot uncertainty method; it is not an additional required figure here.

## 5. Actual figure layout

Produce one two-panel color figure and one two-panel BB figure, with `xyz` and `z_only` as the two panels. Color has four curves labelled d3/5/7/9. BB has two curves labelled `[[72,12,6]]` and `[[144,12,12]]`. Use consistent curve colors/markers within each figure, labelled physical error probability p on x, and the named per-round quantity on y. A logarithmic y scale is required; select readable p ticks at the four actual values.

Use the real installed rsmf formatter and TeX/font setup already verified for the surface report. Generate a vector PDF and a PNG rasterization of that PDF. Verify line/marker/CI coordinates numerically and inspect the rendered output for clipping, legibility, legend placement, and zero-limit arrows. A mocked figure or renamed non-rsmf image is not the deliverable.

Each caption states code/construction, source/noise profile, memory basis, extraction-round convention, decoder/build, detector view,10,000-shot budget, endpoint failure definition, normalization formula, confidence method, zero-count treatment, and treatment of Relay nonconvergence. `xyz` identifies full detector input for Chromobius; do not label it as PyMatching 2.4 correlated decoding.

## 6. Reports and commands

Create `reports/superdense_memory_z_smoke/` and `reports/bb_memory_z_smoke/`, each containing at least:

- `README.md` with caption, findings limited to the smoke, and exact run/analysis/redraw commands.
- `logical_error_per_round.pdf` and `logical_error_per_round.png`.
- `caption.md`, `summary.csv`, and `per_observable_summary.csv` when K>1.
- `plot_metadata.json`, `validation.json`, `provenance.json`, `resolved_config.yaml`, and a checksum inventory of retained raw segments/artifacts.

Keep the raw segments and circuit/DEM/model artifacts under the existing result/artifact policy. Publish compact reviewable reports to Git; do not commit all large transient files or use one file per task. Report which raw artifacts remain local and how to verify their checksums.

Implement family runner scripts and analysis entry points in E06. Example invocation structure, to make real and test before E07:

```bash
conda run --no-capture-output -n qec-decoder-sim \
  bash examples/superdense_memory_z/run.sh \
  examples/superdense_memory_z/baseline_10k.yaml --revision <E06_COMMIT>

conda run --no-capture-output -n qec-decoder-sim \
  python examples/superdense_memory_z/analyze.py \
  --run-dir results/superdense_memory_z_smoke \
  --output-dir reports/superdense_memory_z_smoke
```

Provide equivalent BB commands and a counts-only figure redraw path. `<E06_COMMIT>` is replaced by the actual published scientific source before execution.

## 7. Final audit and acceptance

Verify expected physical/case coverage and exact shot IDs, shared truth across views, fixed-block full-DEM truth replay, K=12 round trips, native prediction/cost spot checks, metadata completeness, recomputed block/per-observable counts, interval transformations, and plotted data. Report actual observed resource/file behavior for the larger models using existing telemetry.

If scientific code or parameters change after E06, freeze a new execution revision and recompute affected results under their new identity; do not relabel old data. Documentation/report-only changes can be a later report commit with the executed source revision retained.

Present both real figures and report links. Set extension status to `AWAITING_USER_REVIEW`. The user's explicit confirmation of these new figures is the final acceptance event.

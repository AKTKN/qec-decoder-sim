# Workstream verification ledger

## R00 baseline audit · 2026-12-03 JST

The accepted code-family checkout was at
`81672c938bb7dc2c7fd3cfa9223eb44c83d3a3ae`. Remote readback agreed. The
initial staged set was empty. The workstream's supplied `SHA256SUMS` check
exited 0 for all eleven files. The new feature branch starts at the accepted
commit. Source, tests and accepted reports remained byte-identical during
the documentation import. Agents use the existing research, implementation,
verification and review roles in flat assignments with a three-agent budget.

The independent R00 packaging audit verified Python 3.12.16 and native
Stim/Sinter 1.16.0, PyMatching 2.4.0, Relay F64 from the pinned commit,
Chromobius original-prior API 1 and rsmf 0.2.1. `pip check` exited 0. The
current project install is editable and resolves into `src` even from
outside the checkout. R03 will verify an installed wheel independently.
The local environment has no PBS command-line client.

The checkout gate ran `python -m pytest tests/benchmark -q -rs --tb=short`
in `qec-decoder-sim` with checkout imports and the separate official stock
Chromobius wheel for comparison. Exit 0, 270 passed, zero skips. The
unchanged source manifest digest is
`42f29a2f790c64b11de6f76dfcd75d6d2018272a4b0b88b0c48c685d10bc4dc3`.
The command record is `build/reproduction/evidence/R00-baseline.json`.
Remote readback matched R00 `d841324836b603e3529e5ce4c0afd568464a0f57`.

## R01 pinned sources and exact counts · 2026-12-03 JST

Separate Relay and color source audits acquired immutable public CSVs,
verified exact Git blobs, and compared their source recipes and licenses.
`python -m reproduction.common.references fetch --role circuit` and
`python -m reproduction.common.references verify --role circuit` exited 0
for the ten Relay artifacts. `python -m reproduction.common.references
normalize` exited 0 with 15 surface, 117 color and 10 BB rows. Of these,
37 initial primary records specify 56,015,512 decoder rows and zero
discards. Four Sparse Blossom timing CSVs contain 33 timing records.
The pinned manifests also identify Gong and the Zenodo BP-LSD BB72/144
data as separate reference sources.

The independent review re-parsed every published primary count and checked
the normalized rows, provenance and source checksums. Its cache symlink
finding was fixed and added to the parser test. `python -m pytest
tests/reproduction/test_references.py -q -rs --tb=short` exited 0 with 11
passes and zero skips. The unchanged source digest in
`build/reproduction/evidence/R01-final.json` is
`72bd47969b9ffb2526c06891593fe27b3a367ee7fc230d5291f4a79a4fa4b28e`.

The strict current color DEM is an explicit reconstruction. The published
distance-three task IDs can be recovered by the historical decomposition-first
recipe, which produces a different native Möbius graph. The selected current
and historical flattened raw parity events agree. The local workstream
uses the current pinned generator and strict raw DEM as specified.

Remote readback matched R01 `8ca52e67f95573be85bf46d28c6160aec72e95f5`.

## R02 science-compatible preparation · 2026-12-03 JST

The named Conda checkout gate ran `python -m pytest tests/benchmark -q -rs
--tb=short --ignore tests/benchmark/test_cluster_packaging.py --ignore
tests/benchmark/test_pbs_deployment.py`. Those two new R03 modules have
their own following gate. Exit 0, 308 passed, zero skips. The selected
unchanged source digest in `build/reproduction/evidence/R02-gate.json` is
`eec10d77ea9b4af68c3b666b63d2515914bae49ef8710237571999da6b67a173`.
Targeted Ruff and staged diff checks passed. The current reader opened all
three accepted P08/E07 runs and read committed batches with their original
execution revisions and row counts.

The artifact provider rechecks the ten exact approved bytes, logical order,
dimensions and source filter. Tests replayed the same measurements through
both views of each circuit. Independent review compared 20 paper Relay
views to original pinned CheckMatrices and BeliefMatching code. Ordered
matrices, priors and biases agreed. It also checked native F64 predictions,
iteration counts, convergence and original prior costs on the same selected
corrections. The production inputs contained no ambiguous aliases or
logical-only mechanisms. A synthetic test retained unambiguous logical-only
events and separate tests rejected lossy aliases. The independent native
evidence SHA-256 is
`89c4ce324a5ccc230f110dcfb8b95e125518440a3d6539d7912db0dd42561bc5`.

The 12 primary color recipes matched the pinned 4d generator and official
stock Chromobius predictions on 384 shared samples. A separate historical
check found one differing prediction out of 256 at d=3, p=.002 between the
prescribed strict raw DEM and the original decomposition-first d=3 task.
Their Möbius models differ. The historical native executable identity
remains unknown.

Remote readback matched R02 `ccabfb94ba7aa61857cf36375edec8ed3304d143`.

## R03 package and PBS integration · 2026-12-03 JST

The source gate ran `pytest` on `test_pbs_deployment.py`,
`test_pbs_runtime.py`, `test_cluster_packaging.py`, `test_api.py`,
`test_resources.py`, `test_resume.py` and `test_workers.py` in the named
Conda environment. Exit 0, 51 passed, zero skips. The unchanged code
manifest digest in `build/reproduction/evidence/R03-final-pool.json` is
`fb4d5df406267d70fac427f55d2e45c6c3de2f7882f705c999b691fe473032c7`.
The independent test reviewer exercised mocked allocations, launcher quoting,
explicit config/resume, inherited environment, and signal and exit forwarding.
A new launcher identity argument required updating two test expectations.
Short native tasks also required a final live-pool observation so that
sampled aggregate RSS included workers before teardown. Both paths were
reverified on the final code. Ruff, shell syntax and staged diff checks passed.

The clean staged candidate `e3e801e8c174b01fc752d6de022298fcc1ed2944`
ran `bash scripts/cluster/bootstrap.sh --offline` and `--verify-only`,
which both exited 0 including `pip check`. The wheel archive SHA-256 is
`add0f494f5e2bd468a9193dce3c5bed9b41d7d6f9e73cdf0d93af2c1a6670c9a`.
`scripts/dev/check_benchmark_wheel.py --fixture cluster-native` installed
that wheel and a separate client outside the checkout with `PYTHONPATH`
unset. Exit 0, native PyMatching, Relay and Chromobius committed 160 rows.
The external coordinator and spawned workers imported their installed wheels.
Bootstrap verified the provider and converter source notices and all 202
installed project records against checkout bytes. It reused the previously
verified pinned native builds. Independent verification additionally fetched
and checked the four immutable Chromobius build source archives.

The actual batch launcher executed locally with fake PBS job metadata and
the real installed package. Exit 0, 128 durable rows. The local harness
observed one qstat query, selected three configured CPUs despite a one-slot
nodefile, measured a 243,302,400-byte sampled process-tree RSS peak, and
removed its private staging directory. The simulated allocation and these
logs provide no compute-node evidence. The bootstrap, external-client and
fake-PBS logs are `R03-final-*.log` under `build/reproduction/evidence/`.

Remote readback matched R03 `b102d2dad35a62ca15530b7cd49207c98ef7e81b`.

## R04 executable reproduction recipes · 2026-12-03 JST

`python -m pytest tests/reproduction -q -rs --tb=short` in the named
Conda environment exited 0 with 27 passes and zero skips. The unchanged
source manifest digest in `build/reproduction/evidence/R04-verified.json`
is `16b804411f8633953f1ada5456aa3618b8f9c7b81d35b691fe9b6dc60ddfe8c0`.
Ruff, individual shell syntax and staged diff checks passed. The plan
expanded to 22 production YAMLs and 3 separate 256-shot pilots, with
explicit budget guards, distinct outputs and an optional 105-case extension.
The BB72 standard pilot has a separate configuration and output.

Independent review resolved the 25 plan YAMLs and compiled all 37
production native arms at their exact probabilities and rounds with zero
shots. It checked destinations, requested budgets, immutable circuit
checksums, model/decoder options, exact Beta-quantile interval endpoints
and the Sinter transform. The evidence is
`build/reproduction/package/r04/exact-plan-models.log`.

All three reference-only CLI reports rendered real rsmf PDFs and PNGs.
The analysis implementer inspected all three. A separate 256-shot native
color run from the source checkout passed the strict join and rendered
reference versus pilot points. From that durable run, `--counts-only`
exported the five-file transfer bundle and `--counts-dir` redrew it with
byte-identical simulation CSV. Tests rejected altered input digests and
changed publisher counts even when supplied a replacement digest.
These probes are R04 evidence. The installed-wheel pilots belong to R05.

Remote readback matched R04 `e07599674f8458418d9e87c494633ddc29fcf223`.

## R05 installed-wheel pilot verification · 2026-12-03 JST

`python -m pytest tests/benchmark tests/reproduction tests/development
-q -rs --tb=short` exited 0 with 377 passes and zero skips from the frozen
checkout in `qec-decoder-sim`. The official stock Chromobius wheel was
available separately for the same-input regression. The unchanged source
manifest digest in `build/reproduction/evidence/R05-regression.json` is
`08b5457fcafa8254824c2adc9117326f59a5d6ee8c7fd579fe0b0eca34d5dd20`.

The separate legacy command on `tests/test_noise_gate_decomposition.py`
and `tests/test_extended_memory_experiment.py` exited 1 with 51 passes,
five failures from the existing optional `ldpc` dependency, and one skip
for an import-error branch because Chromobius is present. No legacy code
paths were altered to suppress these results. The log and source record
are `R05-legacy.log` and `R05-legacy.json` in the evidence directory.

The frozen R04 checkout ran `bootstrap.sh --offline` and `--verify-only`
with exit 0, including `pip check`. The installed project wheel digest is
`6ce9a99c07b5afb04df812c6b6f2216632f4e0a42afd28c4d00366c208b56ab6`.
Four pilots use the installed public CLI from an external working directory
with `PYTHONPATH` unset. The 22 exact production configurations also passed
installed native preflight with zero production shots, yielding actual
per-config memory and writer estimates in `R05-production-preflight.json`.

The original BB144 pilot coordinator received SIGTERM after its first
16-shot task. It drained the already submitted second task, committed
generation 2 with 64 rows, and returned 130. The checkpoint auditor stored
all 64 row digests and the runtime log prefix. Its snapshot SHA-256 is
`add4ad85e6e12fd0199ad40d77fcd54c4c9161fa8e7b999478267a18a66a1e7f`.
Root reserved the automatic continuation's exclusive log to hand off to
a separate tuned command. The first orchestrator therefore exited 1
after capturing the checkpoint. The replacement changes CPU budget from
4 to 8 and fixes both task and native microbatch width to one shot. The
canonical science and analysis identities and durable output path agree.
It read generation 2 and selected five workers under the observed local
memory budget. Its final result is recorded by the continuation gate.

The continuation exited 0 after 1,192.53 logged seconds, with an unchanged
input manifest digest of
`ce90110ad6ecc6064a70b6a7771376b2d6d13e5a534a9eada39f873802b1cd96`
in `R05-bb-resume.json`. The final BB run committed 512 rows, coalesced
into one Parquet segment in generation 81. All four pilots completed.
The local per-arm counts, run IDs and resource measurements are in
[LOCAL_PILOTS.md](LOCAL_PILOTS.md). The supplementary BB72 check confirmed
the full set of 256 shot IDs and the shared 12-bit truth in both views.

The three analysis wrappers completed with exit 0, each generating a
vector PDF, 200 dpi PNG, exact counts, caption and provenance. Root
inspected all three PNGs. The surface counts-only export ran with only
the Conda binary directory in `PATH`. Redraw with the TeX environment
reproduced the original PNG and simulation CSV byte for byte.

| Family | PDF SHA-256 | PNG SHA-256 |
| --- | --- | --- |
| Surface | `1fd6dc8010ec0ed462b2189c6936b821185d7ec308c4158ed27a106dbaa312bd` | `3726b0349c6ea1e15ad448252dffdce7f22e966324cd7ec3481fddc547992795` |
| Color | `56000197169d03dc13c4eac5e5eb125dc628aa4b2d5cc421ef4159f780646bfa` | `cef577c2c7d58aed97b74d0f5f7d54129fd097cfa7664c11d70b68caa86edb4f` |
| BB144 | `1eb765326f60b87ffbcdb9e42c45226b04c9e5b1481800a3bdbd9f8e54f9792f` | `80de2e856f075d5f92e30930f0a9cf5fe07f4764c00f22ca9a8698808a37572b` |

The independent installed-wheel gate replayed all 768 primary physical
shots and checked all 1,536 committed rows across six arms. It matched
14 direct native predictions and prior costs, including BB witnesses
with nonconvergence in both views. All 64 interrupted BB rows survived
byte-for-byte, and the resumed submitted ranges did not repeat those IDs.
The three report audits recomputed the reference joins, counts, confidence
intervals, metric coordinates and pixel-exact PDF rasterizations.

| Local audit output | SHA-256 |
| --- | --- |
| `build/reproduction/pilot-audit/full-audit.json` | `b7a409d931c60fcba1bfe7161a16a640ac69edace84d0ff45fa24173d7736f2c` |
| `build/reproduction/pilot-audit/full-report-audit.json` | `4f871eaf554ec3392d3aee7be9f2145ac132ec1419326761e682791430af9299` |

Remote readback matched R05 `08f751dfb6856ccce952c85d816fba6267ab295f`.

## R06 release and cluster handoff · 2026-12-03 JST

Independent handoff review checked published config paths, analyzer CLI
flags and the old-clone guard against a mocked dirty checkout. Root ran
the exact checkout block against the real remote using an existing test
checkout, first at R04 and then at the R05 documentation tip. The verified
execution inputs matched. The checkout block preserved the original test
clone state and both detached checkouts passed `bootstrap.sh --verify-only`
with exit 0 and a clean `pip check`. Logs are `R06-worktree-check.log` and
`R06-docs-tip-worktree-check.log`. All 11 current Bash fences in the
handoff passed `bash -n`.

The [resource table](RESOURCE_PLAN.csv) joins the 22 exact native model
preflights with the independently computed per-arm pilot timing scenarios.
It matches all 56,015,512 planned decoder rows and 22 distinct executable
paths. Its SHA-256 is
`7019c7136412ae9fa5c8bb13d3b0c3d22b25503806fc7c7bbbed8a0acdb7ce3d`.
The BB144 p=.005 continuation's local task observations imply about
35 decode worker-hours for the 5,000-shot case at the same measured rate.
The table labels ideal wall projections and the assumptions. A compute-node
pilot must verify the actual scheduler resources, imports and checkpoint path.
No PBS submission or publication-budget run was performed.

Remote readback matched R06 `bba3215e4c0eb17b684d3967e0506cf480b34cab`.
The published workstream is `READY_FOR_CLUSTER_PILOT`.

## Local submission script and YAML selection · 2026-12-04 JST

Checkout `ab548e71034f02f7458d0dd035e20768a6c8b319` with the submission
script SHA-256 `ce90f50a1dad907391fb0a85828ec0df7866081c43181ce641a291f674423299`.
`bash -n` passed for the submission script, its ignored copy, the tracked
launcher, and all 14 Bash blocks in the handoff. In `qec-decoder-sim`,
`python -m pytest tests/benchmark/test_pbs_deployment.py
tests/benchmark/test_pbs_runtime.py tests/benchmark/test_cluster_packaging.py
-q -rs --tb=short` passed all 35 tests with zero skips. The fake `qsub` check
passed only the script path and verified that the configured YAML reached
the benchmark and that both scripts forwarded the job PID with `exec`.

A local `bash` invocation of the editable copy used a temporary Color pilot
YAML with a space in its absolute path and a two-CPU budget. The first probe
passed installed-wheel verification and stopped because the simulated PBS
environment lacked a nodefile. With a single-host `PBS_NODEFILE`, the same
path passed verification and committed all 256 rows with native Chromobius
and a spawned worker. The subprocess started outside the checkout with
`PYTHONPATH` unset and used the recorded wheel in `qec-decoder-sim`. The
handoff's frozen executable-input comparison reported no differences.
These checks use simulated scheduler inputs. Compute-node evidence is pending.

## Upstream decoder wheels · 2026-12-04 JST

The active installation paths used VCS requirements for Chromobius and
Relay-BP. Relay-BP's official `v0.3.0` tag resolves to
`5eb5b8fc61b2169066962ef90e4a6826024b5565`, the previous source pin.
Chromobius uses upstream `v1.1.1` at
`efae0325e4a8fc13be981434d38e499aa06b989f`. The binary hashes in the
deployment check came from the official CPython 3.12 wheels after archive
checksum verification against PyPI. [Relay-BP release](https://github.com/trmue/relay/releases/tag/v0.3.0) · [Chromobius release](https://pypi.org/project/chromobius/1.1.1/#files)

- Online bootstrap replaced both same-version source builds in an isolated
  clone of the existing Conda environment. A separate environment from the
  revised Conda lock passed online bootstrap and `--verify-only` with the
  two released wheels. That prefix had no Rust or CMake executable.
  `--offline` reused the verified dependencies and recorded the final
  checkout `127bfe444fac9093d337e13de423bfb67c49819e`. The final project
  wheel SHA-256 was
  `782f9f1e6a321d695bc7407ba30253311993949e9e603f87fdf1bb5eb6b02a71`.
- `scripts/dev/check_benchmark_wheel.py --fixture cluster-native` ran
  from outside the checkout with `PYTHONPATH` unset. The coordinator and
  spawned workers imported the installed wheel and committed 160 native
  rows. A separate Relay replay matched observables, correction weights,
  iterations and convergence byte for byte on 128 shared syndromes,
  including randomized relay stages.
- The full source suite at `5a18227` passed 572 tests with 24 skips using
  the published surface, color and BB144 sweeps from `720e39b` and the
  stock color adapter. Historical original-prior tests accounted for 23
  skips and passed separately against the retained historical installation.
  The remaining skip was the missing-Chromobius import test. The official
  installation also passed 58 focused tests with one historical skip,
  including empty batches, metadata, and analysis with the selected
  current color sweep. The final source passed all eight published plan
  tests against the same reference fixtures.
- The starting main revision `9ee8234` already failed seven strict
  canonical plan tests because its operational sweeps and Relay parameters
  differ from the published presets. The only change to those three YAMLs
  was selection of `chromobius_stock` in the color sweep. The analysis can
  report a reference-comparable subset and still accounts for the full
  pinned reference inventory.
- The local launcher with simulated PBS inputs verified 256 color, 192
  surface and 16 BB144 rows. The final checkout also verified a 32-row
  color pilot, repeated its completed case with identical progress bytes,
  and audited its comparison to published counts. The same analysis read
  the archived D07 color data. These are local launcher checks.

Logs and temporary environments are under `build/upstream-wheel-evidence.*/`.
Actual PBS allocation, compute-node execution and shared storage checks
remain the cluster gate.

### Main integration

The merge combines `fix/cluster-upstream-wheels` at `b93830f` with the
submission settings at `bff427d`. The release inputs match the verified
wheel checkout, and the submission script matches `bff427d` byte for
byte. The fake PBS fixture now provides the `activate` script used by
the submission wrapper and checks that both activation calls select
`qec-decoder-sim`.

The PBS deployment and runtime, cluster packaging, and native paper color
tests passed all 57 cases against the installed wheel from outside the
checkout with `PYTHONPATH` unset. `bash -n` passed for the three cluster
scripts and the 12 Bash blocks in the handoff.

## Editable reproduction configurations · 2026-12-04 JST

The starting revision `cef9e90f4814ac140cf65ab1e05831d4aaced449` rejected the
edited Surface YAML in `python -m reproduction.common.plan` because its
Relay parameters differed from the pinned reference. Deployment also
compared tracked experiment YAMLs against the install receipt. The tested
fix is `e1506f4fb7aa7ef4853559b0fef55ad2af49be3c`. The tested wheel SHA-256
is `530f1c54a3bcf585b58634a0ac72b5b928b31a2a0657c0cdab433b1929f7f103`.
The isolated `qec-decoder-sim` prefix used Python 3.12.16, Stim 1.16.0,
PyMatching 2.4.0, and the official Relay-BP 0.3.0 and Chromobius 1.1.1
wheels.

| Check | Result |
| --- | --- |
| `python -m pytest tests -q -rs --tb=short` with source imports and the legacy LDPC test overlay | 574 passed, 24 skipped, and one existing bit-flip circuit warning. The historical original-prior build ran the 23 skipped native, legacy report and figure cases in separate invocations. The remaining skip exercises the absent-Chromobius import path. |
| Final source and installed regressions | The focused source rerun passed 16 cases. From outside the checkout with `PYTHONPATH` unset, the installed wheel passed 129 reproduction, PBS, packaging and native tests, with the historical original-prior run as the single skip. The first focused run found one stale test path after the submission template rename. The final runs used the tracked template. |
| `bootstrap.sh --offline` and `--verify-only`, `pip check`, and external `check_benchmark_wheel.py --fixture cluster-native` | All passed. The external client committed 160 native rows and confirmed wheel imports in the coordinator and spawned workers. The first external probe rejected the Conda prefix nested in the source checkout. The retry used the isolated checkout and a sibling Conda prefix. |
| `python -m reproduction.common.plan` and `python -m reproduction.common.references verify --role counts --role circuit` | Both passed. The configured maximum decoder rows were 80,000,000 for Surface, 240,000,000 for Color and 50,000,000 for BB144. The published inventories contained 15, 117 and 10 arms respectively. |
| Simulated PBS launch and report readback | The launcher accepted the edited tracked YAMLs after bootstrap and committed 32 Surface, 16 Color and 8 BB144 rows. `qec-benchmark verify`, the family analyzers with `--audit --counts-only`, and portable PDF and PNG redraw passed for all three datasets. The tuned Relay parameters appear in the exported case records. The repeated Surface launch preserved the committed progress SHA-256. |
| Receipt and compatibility | The same receipt verified the YAML-only commit `286bc93cbed87bf5c5e2ad43f1730ef21409cb4d` in the isolated checkout. The local Surface wrapper also selected the complete case with identical progress. A modified reference source manifest failed deployment verification with exit 1. An archived color count export redrew successfully. Shell syntax passed for 12 handoff blocks and four bootstrap or launcher scripts. |

The implementation review checked that the receipt still verifies installed
code and reference manifests, and that tuned cases use distinct IDs with the
same sample set when the circuit and seed are shared. The review and tests ran
in the implementation session. Local evidence is under
`build/configurable-reproduction.Rj4IlQEx/`. Actual allocation and shared
filesystem validation are part of the compute-node pilot gate.

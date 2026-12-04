# Allocation-aware IPC budget verification

## Planning and delivery

The baseline was `8c26e9ddbd3f4177e3fa68bf9172489f77c84036`. Its planner
used `min(64 MiB, memory // 8)` for a whole point's result queue. The baseline
wheel planned 95 workers on the 96-CPU, 350-GiB fixture, with room for eight
full 16,384-shot tasks. The full-roster reservation returned by the real
planner was 8,168,448 bytes per task, from `9,216 + 498 * shots` bytes.
Ninety-five full tasks reserve 740.05 MiB and 190 reserve 1,480.11 MiB.
The original PBS job's 3,199 CPU-seconds, 371 wall-seconds and 6.52 GiB
were user observations. Its scheduler accounting and runtime logs were
unavailable for this verification.

The planner checks worker counts in descending order within the CPU ceiling.
It subtracts the parent, both writer charges, 10% memory headroom and
each worker's resident model and construction or minimum scratch reserve.
The auto cap is the smaller of that remainder and the larger of one eighth
of usable memory or the reservation for `min(in_flight_limit, max(1, workers))`
minimum-sized tasks. The minimum is one shot in auto mode and the requested
shot count for fixed tasks. The coordinator-only path pays for its model
and cache once. The remaining memory determines feasible native microbatches.

The scheduler sizes normal auto tasks against current free bytes and
`result_bytes // ipc_target_slots` using the live roster's widths. The
target slots are bounded by the in-flight limit and the number of minimum-sized
full-roster tasks that can coexist. The writer capacity and timing target
also bound each task. The ordered pool releases reservations after delivery
or discard. An atom copied from part of a larger task owns its writer buffers,
which lets the full IPC arrays be released at delivery. The 256-shot statistical
decision atom, writer defaults and storage format are preserved.
[Resource planner](../../src/qec_decoder_sim/benchmark/runtime/resources.py) ·
[Scheduler](../../src/qec_decoder_sim/benchmark/runtime/workers.py) ·
[Admission](../../src/qec_decoder_sim/benchmark/dataset/admission.py)

| Allocation and profile | Workers | IPC cap | Target slots | Fair-share task cap |
| --- | ---: | ---: | ---: | ---: |
| 96 CPUs, 350 GiB, synthetic wide case, baseline planner | 95 | 64 MiB | 8 full fixed tasks by bytes | — |
| 96 CPUs, 350 GiB, synthetic wide case, auto | 95 | 43.75 GiB | 190 | 496,453 shots |
| Same synthetic case, fixed 16,384 shots, explicit 64 MiB | 95 | 64 MiB | 8 | Fixed |
| Same synthetic case, fixed 16,384 shots, explicit 2 GiB | 95 | 2 GiB | 190 | Fixed |
| 96 CPUs, 350 GiB, prepared Lee/ChromaLift case, auto preflight | 95 | 43.75 GiB | 190 | 121,352 shots |
| 96 CPUs, 512 MiB, PyMatching and Relay profiles | 1 | 64 MiB | 2 | 223,634 shots |
| 96 CPUs, 2 GiB, PyMatching and Relay profiles | 8 | 173.29 MiB | 16 | 75,651 shots |
| 96 CPUs, 4 GiB, PyMatching and Relay profiles | 19 | 72.37 MiB | 38 | 13,252 shots |
| 1 CPU, 2 GiB, heavy isolated-native profile | 0 | 74.95 MiB | 1 | 873,173 shots |

The 2-GiB and 4-GiB cases leave 512,000 scratch bytes per worker after
admitting the largest feasible pool. The serial case keeps its requested
16-shot native microbatch with 320 MiB of scratch and a 300 MiB construction
increment. The prepared Lee preflight requested PBS resources on the local
host. Its writer task limit was 121,352 shots and the writer buffer was 64 MiB.

## Bounded Lee and ChromaLift experiment

The measured case used Lee tri-optimal Z memory at distance 3, 12 rounds and
`p=0.001`, the existing `css_base` and `lee_shared` settings, all ten selected
metadata fields and the same prepared lock and root seed 840173. Each run
committed and verified 262,197 rows. All ten comparisons matched sample and
case IDs, contiguous global shot IDs, truth, predictions, correction weights,
metadata and the fixed-shot decision with 10,350 errors. The native ChromaLift
binary had SHA-256 `1fb9b6060dd17701ab3db4bf34541fd87c3a3fc8e238b42ac47ad1e034f09052`.
The prepared lock digest was
`9f9841d55e20d062d6340c00786f435f393f1f53e2bc82b01587f19bbdc4b63e`.

The local run used four CPUs in the plan, three workers, a 1,536 MiB memory
limit, capped native microbatches of 64 shots and single-threaded native
libraries. The writer used its 64 MiB default, 4 MiB row groups, 128 MiB
segments and 600-second checkpoint timer. Each comparison wrote to a fresh
ext4 directory with compaction disabled. The 8 MiB cap scales the full-size
task restriction to this host, where 64 MiB already fits all six queue slots.
The separate 8,192-shot probe ran all five calibration candidates.

| Task shots | IPC cap, MiB | Wall s | CPU s | Effective cores | Peak tree RSS, MiB | Committed rows/s | Rows/s between first and last data checkpoints | Peak reserved MiB / tasks |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 16,384 | 64 | 7.20 | 12.84 | 1.78 | 519 | 36,408 | 123,032 | 46.74 / 6 |
| 16,384 | 192 (auto) | 6.70 | 13.12 | 1.96 | 525 | 39,135 | 111,252 | 46.74 / 6 |
| 16,384 | 512 | 6.65 | 13.19 | 1.98 | 512 | 39,415 | 115,222 | 46.74 / 6 |
| 16,384 | 8 | 10.21 | 10.91 | 1.07 | 390 | 25,668 | 29,620 | 7.82 / 2 |
| Auto | 64 | 7.63 | 14.12 | 1.85 | 519 | 34,366 | 147,957 | 63.52 / 6 |
| Auto | 192 (auto) | 7.15 | 12.55 | 1.76 | 528 | 36,680 | 120,422 | 85.16 / 6 |
| Auto | 512 | 7.50 | 13.03 | 1.74 | 519 | 34,957 | 115,075 | 84.43 / 6 |
| Auto | 8 | 7.36 | 13.11 | 1.78 | 499 | 35,621 | 90,275 | 7.35 / 6 |

Wall time includes setup, execution and final publication. CPU-seconds use
user plus system time for the coordinator and reaped children over the whole
run. Between the first and last data checkpoints, live child CPU time is also
included. Process-tree RSS was sampled every 100 ms and can count shared pages
more than once. Reserved bytes come from scheduler admission events. The
steady checkpoint window covers the rows committed after the first durable
checkpoint through the end of data publication.

The 8 MiB fixed-size run held one full-size task and briefly two tasks when the
53-shot tail fit. It recorded 15 fixed-size capacity stalls. The corresponding
auto-size run kept six slots by capping normal tasks at 2,560 aligned shots
and committed 39% more rows per second over the whole run. With the same
fixed task size, raising the cap from 8 MiB to auto increased whole-run
throughput by 52%. The comparisons among 64 MiB, auto and 512 MiB used all
six slots. Their single-run timing differences support no speedup estimate
on a 96-CPU allocation. Startup through the first delivered task from each
working process took 2.15–6.00 seconds.

Each main comparison flushed three data checkpoints and three Parquet files
totaling 1,310,086 bytes. The coordinator's kernel write counter rose by
1,536,000 bytes per run. That counter includes progress, manifests and block
allocation effects. All eight runs used the same writer settings and
finished before the 600-second
timer, so the first two checkpoints were buffer-driven and the third was
the final flush. Synchronous delivery plus final flush took 1.15–1.60 seconds,
of which 0.79–1.18 seconds was data checkpoint writing. The data checkpoint
phase committed about 221,000–334,000 rows per second of coordinator flush
wall time. IPC reservations caused no task files.

The fixed-size 8 MiB run waited 5.70 seconds in oldest-future retrievals,
with zero measured time in that wait while a later task was ready. For
fixed tasks with auto IPC, those measurements were 0.65 and 0.04 seconds.
For auto task sizing with auto IPC, they were 1.38 and 0.23 seconds. The
test harness used future-ready timestamps for the latter measurement.
The installed runtime records only the total ordered wait.

An auto/auto debug repeat took 7.26 seconds versus 7.15 in summary mode
and wrote 29,849 log bytes. The difference includes run-to-run variance.
The compaction repeat separately spent 0.52 seconds and 1,294,336 kernel
write bytes compacting three segments to one of 1,285,064 durable bytes.
Scientific rows matched in both repeats.

## Installed execution and continuity

The verification environment was CPython 3.12.16 in isolated environments
based on Conda `qec-decoder-sim`, using Stim 1.16.0, PyMatching 2.4.0, Relay-BP
0.3.0 and PyArrow 26.0.1. The catalog wheel was built from
`21c784829d33a489a3ee350652865293ab7d5b14`. The candidate simulator wheel
SHA-256 was `3e4dc50e6b0f00e928f82c5d096e6caeeb1287ea85bd273103a9b595d486b925`.
The parent and spawned workers recorded simulator imports from the installed
wheel. The archived fixed-run hash inventory and schema-3 adapter handoff
track the exact new operational sources.

An installed baseline wheel wrote 254 fixed-run rows. The updated wheel
continued the same schema-1 run ID to 1,034 rows and verified every prefix
column and original segment checksum. A separate schema-4 rehearsal rendered
and ran the PBS script with a local `qstat` fixture. The baseline wheel
prepared the lock and wrote 257 rows per case. The updated wheel resumed
with two subprocess workers and verified 1,029 rows each for PyMatching
and matrix Relay-BP. The original segments passed SHA-256 readback and all
scientific columns matched a fresh explicit-64-MiB run. The stale runtime
hash failed before execution. Two additional runs with the same lock and
`--max-errors 1` matched adaptive decisions, identities and all 512 rows
across the explicit and auto budgets. Each case stopped at 256 shots.

## Regression commands

The source-tree suites used `MPLBACKEND=Agg`, `OPENBLAS_NUM_THREADS=1` and
`OMP_NUM_THREADS=1`. The final suite used the isolated wheel environment's
`bin` at the front of `PATH` for shell subprocesses. Test temporary
directories and JUnit XML files were kept on ext4.

| Gate | Command and import mode | Exit | Passed | Failed | Skipped | Errors |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Baseline | `PYTHONPATH="$PWD/src" conda run --no-capture-output -n qec-decoder-sim python -m pytest tests -q -rs --tb=short` | 1 | 697 | 32 | 28 | 6 |
| First focused run | `PYTHONPATH="$PWD/src" "$test_python" -m pytest tests/benchmark/test_{config,resources,tuning,workers,dataset_scheduler,dataset_execution,compact_runtime_logging,pbs_runtime,platform_campaign,dataset_identity,matrix_dataset_runtime}.py -q -rs --tb=short` | 0 | 112 | 0 | 0 | 0 |
| First installed full run | `env -u PYTHONPATH "$test_python" -m pytest tests -q -rs --tb=short` | 1 | 774 | 5 | 35 | 0 |
| Final full run | `PYTHONPATH="$PWD/src" "$test_python" -m pytest tests -q -rs --tb=short` | 0 | 779 | 0 | 35 | 0 |
| Separate historical Chromobius fork | `PYTHONPATH="$PWD/src" conda run --no-capture-output -n qec-decoder-sim python -m pytest tests/benchmark/test_chromobius_native.py -q -rs --tb=short` | 0 | 21 | 0 | 0 | 0 |

`test_python` was `wheel-env/bin/python` under the evidence directory. The
baseline failures were prerequisites: missing circuit cache entries, missing
`ldpc`, and the default environment's historical Chromobius build in tests
requiring the stock wheel. The verified circuit and counts check was
`python -m reproduction.common.references verify --role counts --role circuit`
and exited 0. The first installed suite exposed four source-or-shell test
assumptions and the schema-3 continuation fingerprint mismatch. The final
source suite used the required test import paths and the audited hashes.
The stock suite exercised the public Tesseract subprocess and original-prior
Relay and PyMatching. Its skips cover historical fork configurations,
an archived BeamSearch wheel, an archived matrix-linked Tesseract wheel,
and the missing-Chromobius import path. The targeted original-prior
Chromobius suite ran separately against the local historical wheel.

The installed gates used `python -I -m build --wheel --no-isolation`,
`python -I -m pip check`, and the installed `prepare`, `preflight`,
`submit --dry-run`, `run` and `verify` commands from outside the checkout
with `PYTHONPATH` unset. The replay, local PBS rehearsal and all ten
performance comparisons exited 0. Planner outputs, the measurement harness,
runtime YAMLs, logs and XML reports are retained locally under
`build/dynamic-ipc-budget-evidence/`.

Real PBS performance is `NOT_MEASURED`. The [PBS runtime profile and update
procedure](package_first/PBS.md#ipc-budget-and-task-sizing) include the
single-wheel reinstall, preflight, script regeneration, and `qsub` commands
to continue the same lock and durable dataset after the previous job ends.

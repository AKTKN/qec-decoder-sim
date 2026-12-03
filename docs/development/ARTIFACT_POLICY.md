# Artifact and evidence policy

## Tracked deliverables

Track implementation, meaningful tests, YAML examples, shell/Python entry
points, dependency specifications, sanitized environment/source provenance,
phase evidence summaries, and development documents. For the final smoke,
create a compact report directory such as `reports/surface_memory_z_smoke/`
containing the 48-row summary, figure data, caption, resolved scientific config,
run/source hashes, validation report, PDF, PNG, and rerun instructions.

The normal raw run directory is separate, for example `results/`. Keep all
480,000 per-shot records available locally through the result reader. Record
their checksums and actual location in local state; do not insert arbitrary
machine-specific absolute paths into public provenance. Input detectors need
not be persisted when the pinned sampler identity and truth/result envelope
satisfy the reproducibility contract. A release summary must state what was
retained and how it can be regenerated.

## Ignored local artifacts

Merge `gitignore.fragment` into the existing `.gitignore`, preserving existing
rules. Ignore Conda/venv directories, build outputs, raw runs, transient
checkpoints, installer conflict staging, caches, and verbose logs. Do not
blindly ignore or delete previously tracked scientific data. Do not upload a
large run to Git or a new external storage service without an explicit need.

Test and experiment command logs may contain local paths. Keep full logs under
`build/verification/`; commit concise results with hashes and relevant failure
details. Never record tokens, full environment variables, credential-bearing
remote URLs, or private authentication files in provenance.

## Evidence requirements

The minimal gate record contains phase, tested source identity (including dirty
files when applicable), actual argv/cwd, Python/import origin, environment,
exit status, test totals and mandatory skips, reviewer findings, and changed
paths. Include measured resource behavior when that phase requires it. A
passing exit code alone does not establish scientific correctness.

Use `scripts/dev/run_logged.py` to execute a command without a shell and record
its log, exit code, and content hashes, or an equivalent reviewed mechanism.
It is an evidence helper, not a phase judge, scheduler, or test-result parser.
List the relevant source/tests/configs with `--hash-path`; do not hash the whole
environment or raw dataset per command. Stop writers during the gate.

For example, run from the repository root with a fresh evidence filename:

```bash
conda run --no-capture-output -n qec-decoder-sim python scripts/dev/run_logged.py \
  --record build/verification/P01-attempt-01.json --cwd . \
  --hash-path src --hash-path tests --hash-path pyproject.toml \
  -- python -m pytest tests/benchmark/test_models.py -q -rs
```

That test path is a P01 implementation target. Use actual paths after they
exist. Inspect `hash_changed`, missing hash paths, skipped symlinks, and the
test report; the wrapper's success does not override an invalid evidence set.
The helper's own regression tests are in `tests/development/test_run_logged.py`.

The final experiment provenance distinguishes source revision, dependency/source
pins, resolved science configuration, sample identity, runtime decisions, and
analysis version. Timing and file layout may vary with resource tuning;
scientific arrays and sample IDs must meet the defined reproducibility tests.

## Review handoff

Publish a self-contained report with the actual figure and numeric inputs,
not a plot of synthetic expected performance. Synthetic data are permitted for
plot unit tests and TeX preflight only and must remain labeled as such. The
figure caption states the effective per-round convention and interval method.
User approval is recorded only after the user inspects the delivered result.

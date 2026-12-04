# DEM manager verification

All phases use the named Conda environment. The shared prefix carries
historical native builds. A separate cloned prefix carries the official
wheels and is the deployment verification environment. Large outputs are in
`build/dem-manager-evidence/` at the workspace root.

## DM00 · 2026-12-04 JST

Baseline source `cf17aaa89325b271b71d936b2982d4ad294d4046` was identical
in the local main worktree, `origin/main` and the remote readback. The clean
tracked baseline and each pre-existing worktree were preserved. The feature
worktree starts at the same commit. See the [source audit](SOURCE_AUDIT.md)
for file digests, primary-source pins, and the upstream behavior probes.

| Verification | Result |
| --- | --- |
| `python -I src/qec_decoder_sim/benchmark/deployment.py check-native {runtime,relay,chromobius}` in the release clone | All three exited 0. Stim/Sinter 1.16.0, PyMatching 2.4.0, Relay 0.3.0, Chromobius 1.1.1. Official Relay binary SHA-256 `fa0c27b05cbe777764e0d87623f6dde8a44a1ea62313995e409c1b64b3e08453`. Stock Chromobius binary SHA-256 `b22d4ca6c19675f06cca08a84daf2c12f173d89bb430ca47a3cff237ef6c6500`. |
| `python -m pip check` in each environment | Both exited 0. |
| `python -m reproduction.common.references verify --role counts --role circuit` | Exit 0 using actual cached pinned circuit artifacts in the untouched checkout. |
| `python -m pytest tests -q -rs --tb=short`, untouched main with official native and ldpc/tqdm overlays | Exit 1. 565 passed, 7 failed, 24 skipped. The seven strict-plan checks assume published presets where the current operational YAMLs differ. Stock execution skips 23 tests that require the historical Chromobius API and one import-error test. |
| `python -m pytest tests/reproduction/test_dataset_plan.py -q -rs --tb=short`, disposable source archive and published sweep inputs | Exit 0. 8 passed. The isolated sweeps come from `720e39bf7b14db9baa572377cac06051c36460e5` with the active stock color adapter. |
| Historical original-prior native and analysis tests | Exit 0. 26 passed, including the 23 historical paths skipped with the stock installation and a real comparison to the stock binary. |
| `python scripts/dev/check_native.py` on the untouched checkout | Exit 1. With explicit source imports the script expects a VCS Relay requirement removed by the official wheel bootstrap. The active deployment checks and native tests above verify the installed builds. |
| Full-suite probe with historical natives on untouched main | Exit 1. 569 passed, 20 failed, 6 errors, 1 skipped. The shared historic native ABI is incompatible with the stock-only tests. The official wheel rerun classified the remaining seven failures above. |

[Baseline fixture digests](BASELINE_FIXTURES.json) include full model,
case, sample and point/store IDs, exact ordered H/O/prior digests for raw
and paper Relay, decoder descriptors and typed row digests. Official
fixtures include interrupted v1 surface (28 rows), interrupted v2 pinned
paper surface (9 rows), v3 surface (132 rows), v3 paper surface (21 rows),
and v3 stock color (34 rows). A separate historical capture contains the
same v1/v2 scenarios and v3 original-prior color (34 rows). The baseline
verifier reopened copies and resumed or extended all eight stores with two
CPUs, exercising a spawned worker and confirming complete saved prefixes
and unchanged IDs. Raw stores and initial manifests live under
`build/dem-manager-evidence/baseline/{official-fixtures,historical-fixtures}`.

The repo-root working directory selects the checkout when replaying
`scripts/dev/capture_dem_baseline.py`. Use `PYTHONPATH` with that checkout's
`src` first. The verifier used the retained official wheel overlay for the
official fixtures and the named Conda source builds for the historical
fixtures. The actual fixture capture code SHA-256 is
`7c14dbecb87fc50186be5c81d311f93bbf19b5c3ee068d83793941121df70eb2`.
The `resume` command takes a fresh output directory, the original baseline
directory via `--capture-directory`, and `--workers 2`.

The independent baseline review identified the serialized-view slot default,
fixed-run exact source transitions, release package-data checks, and
case-view reuse as implementation constraints. The research and verification
agents completed their read-only and ignored-output assignments.

The tracked fixture tool passed Ruff. Its reviewed copy rechecked all five
official fixtures on unchanged main and preserved the exact prefixes.

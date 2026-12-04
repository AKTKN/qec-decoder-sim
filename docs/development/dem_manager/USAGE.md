# DEM matrix preparation

`qec_decoder_sim.dem_manager` builds sparse check and observable-flip
matrices from a Stim detector error model (DEM). Install the core
`qec-decoder-sim` package to use this interface without decoder packages.

## Prepare a DEM directly

```python
import numpy as np

from qec_decoder_sim.dem_manager import DemMatrixSpec, build_dem_matrices

model = build_dem_matrices(
    "error(0.01) D0 D1 L0\nerror(0.02) D0 D1 L0\nerror(0.03) L0",
    spec=DemMatrixSpec(),
)
H, O, p = model.H, model.O, model.priors
prediction, cost = model.evaluate_corrections(np.array([[1, 0]], dtype=np.uint8))
assert prediction.tolist() == [[True]]
np.testing.assert_allclose(p, [0.0296, 0.03])
```

`H` and `O` are binary CSR matrices. Each column represents a variable with
one original effective prior in `p`. The default joins only variables with
equal detector and observable supports. For independent events with
probabilities `p_j`, the merged variable is their parity. Its probability is
`(1 - product(1 - 2*p_j)) / 2`. Disjoint merge groups and their joint
supports preserve the joint distribution of the detector and observable
flips. If two events have the same detectors and different observables,
merging them would lose which logical flips occurred. A detectorless
logical event still contributes to the observable distribution.

| Spec | Use |
| --- | --- |
| `DemMatrixSpec()` | Exact joint-support merging of raw instructions |
| `DemMatrixSpec(merge_policy="none")` | One column per flattened raw error instruction in source order |
| `DemMatrixSpec(input_dem="decomposed")` | Exact joint-support merging of whole events. Their `^` components share one Bernoulli draw. |
| `DemMatrixSpec(merge_policy="detector_only")` | Source-style detector grouping with observable alias rejection |
| `DemMatrixSpec(merge_policy="detector_only", observable_conflicts="last_wins")` | Historical approximation that keeps the last observable support, warns on aliases, and records loss of the joint-distribution guarantee |

The stored buffers are read-only. Use `H.copy()`, `H.tocsc()` or
`p.copy()` when a consumer needs its own writable arrays. Supply
`detector_map=(...)` to identify the full detector ID for each local row.
With the default map, the IDs are local to the input DEM.
`model.source_to_column` maps each flattened error instruction to a model
column.

For a selected correction `e_hat`, observable estimates are
`O @ e_hat` modulo two. The cost sums `log1p(-p_j) - log(p_j)` over its
selected columns. A merged model has its own probability vector and
correction variables, so its cost generally differs from a raw cost.
The manager preserves endpoint priors. Selecting both a zero-prior and
a unit-prior variable gives an undefined sum and raises an error.

## Use the model in a benchmark

In schema version 3, select a `preprocessing` block for each matrix-aware
case. Set `preprocessing: {}` to select the exact default. The simulator
resolves this mapping and passes the case's `parameters` to the decoder.

```yaml
decoders:
  - id: relay_merged
    adapter: relay_bp_matrix
    views: [z_only]
    preprocessing:
      input_dem: raw
      merge_policy: detector_and_observable
      observable_conflicts: error
    parameters:
      stop_nconv: 1
```

The circuit provider prepares the selected `xyz` or `z_only` view. The
factory sees its already ordered detector and observable rows.
All cases still use the same physical shots from the full raw sampling DEM.
Matrix preparation is local to the case model and leaves the sampling
identity intact.

The native `relay_bp_matrix` adapter accepts raw matrix input with
priors strictly between zero and one. It uses the selected Relay correction
to report the original-prior cost, observable flips, `relay_bp.iterations`,
and `relay_bp.converged`.
`relay_bp` retains its historical raw mechanism representation.
`paper_relay_check_matrices` retains its audited paper-specific model.
The matching and Möbius adapters continue to use their native inputs.
The standalone `beliefmatching_check_matrices` helper and the legacy
`utils.dem_utils.detector_error_model_to_check_matrices` utility provide the
audited six-field historical interface. See the
[conversion contract](DEM_MANAGER_CONTRACT.md) and [source audit](SOURCE_AUDIT.md).

### Run the installed example

Use the feature build of the simulator and its native dependencies from the
[repository installation guide](../../../README.md#install). Run the
following in the `qec-decoder-sim` environment. Set `repo` to the absolute
checkout path.

```bash
repo=/absolute/path/to/qec-decoder-sim
example_build=$(mktemp -d)
(
    set -e
    cd "$example_build"
    unset PYTHONPATH
    cp -R "$repo/examples/dem_matrix_client" ./source
    python -m pip wheel --no-deps --no-build-isolation --no-index --wheel-dir ./wheels ./source
    python -m pip install --no-deps ./wheels/qec_dem_matrix_example-0.1.0-py3-none-any.whl
    python -m qec_dem_matrix_example
    python -m qec_decoder_sim.benchmark preflight "$repo/examples/dem_matrix_client/small.yaml"
    python -m qec_decoder_sim.benchmark run "$repo/examples/dem_matrix_client/small.yaml"
    python -m qec_decoder_sim.benchmark verify "$repo/runs/dem_manager/surface_matrix_client"
)
```

The copied package source and example wheel are staged in `example_build`.
The dataset paths in both configurations resolve relative to the YAML files.
The benchmark commits results under the checkout's ignored
`runs/dem_manager/` directory even when launched elsewhere.

The [surface example](../../../examples/dem_matrix_client/small.yaml)
uses 32 physical shots. A two-CPU allocation lets the coordinator spawn
a worker. The external adapter and matrix Relay-BP share the same raw
joint-support model. PyMatching uses the decomposed artifact from that
view. The example adapter selects an empty correction for every shot and
records the input syndrome weight in `example.syndrome_weight` with dtype
`uint32`.

The [BB72 example](../../../examples/dem_matrix_client/merged_bp.yaml)
uses 64 physical shots, one Z-only view, and three Relay cases. Use the
same preflight and run commands with `merged_bp.yaml`, then verify
`runs/dem_manager/bb72_matrix_conversion_comparison` at the checkout root.
The legacy raw and explicit unmerged cases have the same ordered inputs.
They have separate decoder case IDs. The exact merged case is identified
by its own model manifest. These small runs demonstrate case wiring and
continuation.

### Inspect and regenerate a saved model

The dataset reader exposes immutable case artifacts. The simulator records
the resolved policy, model hash, selected DEM derivative, and detector map.
`weight.json` contains the matrix manifest with array and lineage digests.
This example regenerates the model for the `relay_matrix` case in a fresh
surface run.

```python
import json

from qec_decoder_sim.benchmark import open_dataset
from qec_decoder_sim.dem_manager import DemMatrixSpec, build_dem_matrices

dataset = open_dataset("runs/dem_manager/surface_matrix_client")
case, = dataset.iter_cases(decoder="relay_matrix", mode="xyz")
manifest = json.loads(case.read_case_artifact("weight.json"))
spec = DemMatrixSpec(**manifest["spec"])
text = case.read_case_artifact(f"view.{spec.input_dem}.dem").decode("utf-8")
detector_map = tuple(json.loads(case.read_case_artifact("detector_map.json")))
model = build_dem_matrices(text, spec=spec, detector_map=detector_map)
assert model.manifest() == manifest
assert model.model_hash == case.state.record["view"]["matrix_model_hash"]
```

Run this snippet from the checkout root or pass an absolute dataset path.
`dataset.summary()` reports committed counts and `dataset.verify()` checks
those counts against a streaming recount. `dataset.iter_batches()` reads
predictions, costs, typed metadata, and the evaluation truth for analysis.

### Continue an existing case

Keep the existing adapter alias and scientific configuration when resuming.
The audited built-in aliases retain their case IDs with the original models
and verified dependency identities. A `module:factory` adapter follows the
external factory fingerprint rules. For a fully qualified in-package factory
such as `qec_decoder_sim.benchmark.adapters.relay:create_relay`, the inventory
covers the Python sources and native libraries under the `qec_decoder_sim`
package root. A simulator upgrade can change that case ID even when the
sample and matrix model match. Existing committed cases remain readable by
their original IDs. [Continuation verification](VERIFICATION_LOG.md#dm03--benchmark-preparation-and-identities)

## Migrate a matrix-native BP adapter

Keep the importable `factory(view, parameters)` and
`decode_batch(detectors)` signatures.

1. Set `create_decoder.requirements = DecoderRequirements(decomposed=False, matrix_input=True)`
   for a raw matrix consumer. Enable `decomposed` if the factory also uses
   the strict decomposed artifact.
2. Read `model = view.matrix_model` in the factory and require explicit
   preprocessing. Pass `model.H`, `model.O`, and `model.priors` to the
   existing native decoder constructor with the same algorithm parameters.
   Keep its validation, workspace limits, and output extraction. For example,
   the MERO-BP adapter can replace its raw DEM conversion with the prepared
   model at its existing `MeroBPDecoder(H, O, priors, ...)` call.
   [Pinned MERO-BP adapter](https://github.com/AKTKN/mero-bp/blob/561de4b86fa22749badc9c450665a10275743df0/python/mero_bp/integrations/qec_decoder_sim.py)
3. Set `dem_kind=model.spec.input_dem` on the descriptor. Declare
   `CorrectionWeightSpec("prior_log_odds_sum", "dem_matrix_variable", "dem_matrix_original_priors", model.model_hash)`.
   If exposing a `weight_artifact`, return `model.manifest()`.
4. Return `bool[B, K]` observable estimates and `float64[B]` costs from the
   same selected correction. Use `model.evaluate_corrections(corrections)`
   if the native result provides the corrections, or retain its equivalent
   calculations. Declare `batch_invariant` after verifying that the
   adapter produces the same results across valid batch splits.
5. Install the factory package in the worker environment and use its
   `module:factory` name in schema version 3. Set
   `merge_policy: none` with `input_dem: raw` to check previous raw ordering
   and priors. Add an exact merged case separately when comparing policies.

The equivalent direct Python API is
`compile_decoder(DecoderSpec("module:factory", preprocessing=DemMatrixSpec()), prepared_view)`.
Set `input_dem="decomposed"` in the spec for a decomposed matrix consumer
and prepare that derivative before compiling. The decoder receives only the
detector batch. External metadata such as `mero_bp.converged` is available
for analysis. The `logical_or_nonconverged` stopping metric recognizes
`relay_bp.converged`. Use `logical_mismatch` with external metadata names
such as `mero_bp.converged`.

## Temporal extensions

A future window stage can use the ordered full detector IDs and source
lineage to choose local rows, track which mechanisms cross the boundary,
and pass boundary state to the next window. Give its output a new model
identity that records the selection, transformation and boundary
conventions. Dropping rows marginalizes over them. Conditioning needs a
specified syndrome and a posterior model, with the decoder restricted to
the information available at its window. The present API prepares a fixed
DEM model per detector view.

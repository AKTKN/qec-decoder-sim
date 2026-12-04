# DEM manager handoff

The feature is on `feat/dem-manager`. Its starting point is
`cf17aaa89325b271b71d936b2982d4ad294d4046` and its verified wheel was built
from `10f90d62e3e3b74f0376a5bb81d21d0d7fe26199`. The remote main ref
advanced independently to `cef9e90f4814ac140cf65ab1e05831d4aaced449`
during verification. The feature retains its audited base. See the
[phase status](STATUS.md), [decisions](DECISIONS.md), and
[verification ledger](VERIFICATION_LOG.md).

## Prepare and consume a model

```python
from qec_decoder_sim.dem_manager import DemMatrixSpec, build_dem_matrices

model = build_dem_matrices(
    "error(.01) D0 D1 L0\nerror(.02) D0 D1 L0\nerror(.03) L0",
    spec=DemMatrixSpec(),
)
H, O, priors = model.H, model.O, model.priors
```

The default produces two columns with priors 0.0296 and 0.03. Equal
normalized detector and observable supports form one independent parity
variable. This preserves the full joint distribution of detector and
observable flips. Each decomposed instruction is one event across its
separator-delimited components. Detectorless logical flips and declared
shape survive conversion. A SHA-256 manifest covers the exact input text,
ordered sparse arrays and priors, the resolved policy, the detector map
and the source lineage.

`merge_policy="none"` retains one variable per flattened instruction.
Strict detector-only grouping rejects differing observable supports. The
explicit `last_wins` policy records observable replacement and can change
the joint distribution. The legacy six-field converter retains
BeliefMatching's distinct edge relation, permissive partial-component
behavior when requested, and CSC output. The
[source audit](SOURCE_AUDIT.md) records the pinned BeliefMatching, Relay and
PriorTilt sources and license treatment.

In v3 YAML, set `preprocessing: {}` on a `relay_bp_matrix` case for the
exact default. The factory receives the already projected
`view.matrix_model`. Continue ordinary `relay_bp` and
`paper_relay_check_matrices` cases with their existing adapter names.

For another BP package, declare
`create_decoder.requirements = DecoderRequirements(decomposed=False, matrix_input=True)`
and pass `model.H`, `model.O`, and `model.priors` to the existing
constructor. Preserve its algorithm and parameter handling. Declare the
matrix model hash and original-effective-prior reference in its
`DecoderDescriptor`. Use `model.evaluate_corrections` or equivalent
native scoring on the same selected correction for both observable
prediction and cost. Use `merge_policy: none` for a raw-model parity
check before enabling exact merging. [External adapter migration](USAGE.md#migrate-a-matrix-native-bp-adapter)

The benchmark continues to sample from the full raw DEM. The matrix
model is an input to the selected decoder. The dataset stores
`weight.json` alongside the exact DEM derivative and detector map.
Readers can regenerate the model and verify its hash from those
artifacts. [Saved model inspection](USAGE.md#inspect-and-regenerate-a-saved-model)

## Install the feature

Use a separate checkout for the feature.

```bash
git fetch origin refs/heads/feat/dem-manager
git worktree add --detach ../qec-decoder-sim-dem-manager FETCH_HEAD
cd ../qec-decoder-sim-dem-manager
git rev-parse HEAD
bash scripts/cluster/bootstrap.sh
bash scripts/cluster/bootstrap.sh --verify-only
```

The official Relay-BP 0.3.0 and Chromobius 1.1.1 pins remain in the
bootstrap. The tested simulator wheel SHA-256 is
`6a6e06f1dde6a4801dd06f87300475cb8bb34e089458a6d726418a0bbb56b244`.
The [installed surface example](USAGE.md#run-the-installed-example) shows
the separate factory wheel and a spawned run. The
[BB72 config](../../../examples/dem_matrix_client/merged_bp.yaml) compares
the legacy, unmerged and merged Relay models with 64 shots.

## Verification scope

Eight actual pre-feature stores reopened and continued with unchanged
full identifiers, ordered raw/paper matrices and committed row prefixes.
The matrix adaptive test used separate error-threshold and precision
stops, interruption, spawned continuation and partial-cap extension. The
[45-scenario evidence index](TEST_EVIDENCE.md) lists the tests and actual
results. The [pilot inventory](PILOT_INVENTORY.json) records 312 verified
native decoder rows from 52 physical shots on surface, superdense color,
BB72 and BB144. BB72 Z-only reduced from 2,592 to 2,232 columns. BB144
reduced from 69,912 to 67,752 in XYZ and from 10,368 to 8,784 in Z-only.

The installed external matrix client verified 96 rows. The local
simulated PBS launcher verified 48 matrix surface and 16 stock-color
rows, with spawned workers and installed package identity checks. Actual
PBS allocation and compute-node shared-storage validation remain cluster
checks. The local pilots use small verification budgets.

The audited baseline's operational sweeps and pinned published plans
use different inputs for seven strict reference-plan tests. The feature
reproduces those seven baseline failures verbatim. The archived
published-input suite passed 658 tests with 24 skips and zero failures.
All 26 historical-native checks passed separately. The
[verification ledger](VERIFICATION_LOG.md#dm06--release-and-deployment-verification)
records the exact commands, the untouched-checkout comparison, and the
remaining missing-import test skip.

The fully qualified import path for a factory inside the simulator
continues to fingerprint that entire installed package. Its case ID can
change across a simulator upgrade. The audited built-in aliases retain
their original identities, and archived cases remain readable. Native
matrix Relay supports raw models with open-interval priors. The generic
manager supports endpoints and whole decomposed events. Its explicit
maps and lineage are available for independent future temporal
transforms. This workstream delivers fixed per-view preparation. All
source changes are confined to the simulator repository.

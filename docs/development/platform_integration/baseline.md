# Platform integration baseline

I00 verified the starting points for this workstream on 2026-12-04.

| Repository | Observed main and remote HEAD | Integration branch |
| --- | --- | --- |
| AKTKN/qec-decoder-sim | `fe73e92156543e6e566b48dbe2eb5cf004f11b3e` | `feat/platform-integration` |
| AKTKN/qec-benchmark-catalog | `f46c748e658c8885e2fc40a426b040bacd979373` | `feat/simulator-integration` |
| AKTKN/mero-bp | `561de4b86fa22749badc9c450665a10275743df0` | `feat/platform-consumer` |

The checked-out MERO repository is under `MERO_BP_main_cluster_setup/mero-bp`.
All three feature worktrees started at the local and upstream heads above. The
simulator's untracked `qec-dem-manager-kit/` remains in the original checkout.
Catalog and MERO had clean trees. The workspace root has individual repositories
and a control directory.

## Baseline checks

| Check | Executed result |
| --- | --- |
| Simulator DEM manager, matrix preparation, adaptive matrix dataset runtime, native Relay matrix | 85 passed against the baseline checkout |
| Catalog offline suite | 202 passed in the catalog's existing environment |
| MERO Python regression against the accepted native wheel | 20 passed |
| Official stock Relay and official stock Chromobius | 17 Relay native checks passed, one admission check deselected in the native-only selection. Stock Chromobius weighted predictions agreed exactly with its direct native call on 128 accepted d3 color samples. |
| MERO direct native fixture | Five shots agreed exactly across single, batch and permutation calls. Independent GF(2) syndrome/observable and original-prior cost checks agreed. |

The simulator checks used Conda `qec-decoder-sim`, Python 3.12.16,
Stim 1.16.0, NumPy 2.5.5, SciPy 1.18.1, PyMatching 2.4.0, and
PyArrow 26.0.1. The environment initially imported an older simulator wheel,
an early scalar MERO wheel, and a historical Chromobius fork. Source checks
used the audited simulator checkout explicitly. The old MERO wheel failed
sparse-offset validation. The accepted final wheel passed with SHA-256
`d4a45faa24a70db09308399de6932c09aa975056955ae52939ffb5f070c9c19a`.
The native stock check explicitly used the official Chromobius 1.1.1 and
Relay 0.3.0 wheel overlay. Logs and independent review reports are in
`qec-integration-control/`.

The simulator's existing native adaptive fixture covers committed-prefix
continuation. The fixed-run compatibility receipt already recognizes reviewed
benchmark source snapshots. Preserve both through the new platform contracts.

The current workstream authorizes a new simulator pin for new MERO campaigns
and the shared launcher. MERO's original integration continues to use raw DEM
instruction variables and syndrome-derived shot identities. The accepted native
algorithm and historical results are the baseline for this workstream.

## Cluster access

The configured `cluster` SSH alias timed out during the banner exchange.
The configured `akeno` alias reached SSH and rejected configured public-key
authentication. No PBS allocation has been established. The controller will
continue local verification and prepare the offline deployment bundle.

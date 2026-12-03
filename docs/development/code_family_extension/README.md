# Standard circuit provider extension

This work extends the accepted surface-memory benchmark with superdense color and Gong BB memories. The implementation belongs to the current `qec-decoder-sim`; the independent circuit catalog remains a parallel project. The small circuit/provider objects introduced here are an integration boundary for that future catalog, not a complete catalog schema.

## Reading order and authority

Read `CURRENT_IMPLEMENTATION_REVIEW.md`, the two `*_UPSTREAM_AUDIT.md` files, `ARCHITECTURE.md`, `DEM_AND_NOISE_CONTRACT.md`, `CHROMOBIUS_COST.md`, and `SMOKE_AND_FIGURES.md` before implementation. `PHASES.md` and `TEST_MATRIX.md` specify the execution gates. `CONTROLLER.md` specifies delegation and publication. `STATUS.md` belongs only to this extension.

Latest user instructions override this handoff. Among these documents, scientific invariants and the explicit smoke budget take priority over illustrative API names or module paths. Resolve a material conflict in `DECISIONS.md`; do not silently relax a gate. Proposed public names may be adapted to the current code when responsibilities, compatibility, and tests remain equivalent.

## Starting evidence

| Item | Identity |
| --- | --- |
| Reviewed runtime HEAD | `b0f320f88f2dba060e27310f99a74b4f08729544` |
| Runtime branch | `feat/benchmark-platform-v1` |
| Accepted surface run source | `6ecf31ba42ccc15a081518e6b0f8f09a9f978b73` |
| Color generator source | `quantumlib/chromobius@c407dd3c8cbac1ace62dcf39d42b7df364461673` |
| Native color decoder probe | Chromobius 1.1.1; release tag commit recorded in color audit |
| BB generator source | `gongaa/SlidingWindowDecoder@05d6b1f478f2b044effdc7477278647dfb99db07` |
| Existing Relay source | `trmue/relay@5eb5b8fc61b2169066962ef90e4a6826024b5565` |
| Probe Stim | 1.16.0 |

These pins identify reviewed inputs. E00 records the actual local checkout and detects subsequent changes. Do not replace a newer implementation merely to match this table.

## Deliverable boundary

The extension includes source audits, standard providers, independent public composition, a Chromobius adapter and required metadata fork, native/module tests, YAML/shell examples, and two fixed-budget smoke reports. It does not add sliding-window decoding, a live catalog service, GPU execution, or another scheduler. Keep existing surface behavior and historical report readers usable.

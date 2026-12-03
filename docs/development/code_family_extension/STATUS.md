# Code-family extension status

This file tracks the new extension. The accepted P08 surface status remains historical evidence in the repository.

| Field | Initial value |
| --- | --- |
| State | E01_VERIFIED |
| Current phase | E01 |
| Reviewed baseline | `b0f320f88f2dba060e27310f99a74b4f08729544` |
| Actual local HEAD / branch | `b0f320f88f2dba060e27310f99a74b4f08729544` at start |
| Extension branch | `feat/code-family-extension` from the accepted surface baseline |
| Conda environment | `qec-decoder-sim`; Stim 1.16.0, PyMatching 2.4.0, pinned Relay and rsmf verified |
| Active agent ownership | Root integrates E01; E00-C and E00-B independently verified source lineage; E04-N researches native patch |
| Active smoke processes | None |
| Last verified extension phase | E01 |
| Last published extension SHA | E00 `91814ec13d44c04beaa9da25c6b62043a5fd6740` |
| Native Chromobius fork | Writable user fork `AKTKN/chromobius` verified. Stock release requires an exact-cost patch. |
| User acceptance | Not yet requested for the extension |

## Next action

Publish E01. Integrate the pinned superdense (E02) and Gong BB (E03) providers serially while the reviewed native Chromobius fork builds.

## Controller ledger template

For each update record phase/state, current source identity, owned paths, running agents/processes, test result and evidence path, last remote-verified SHA, blockers, and the next concrete action. Do not put an expected result into a completed-result column.

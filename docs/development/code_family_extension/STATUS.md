# Code-family extension status

This file tracks the new extension. The accepted P08 surface status remains historical evidence in the repository.

| Field | Current value |
| --- | --- |
| State | E05_VERIFIED |
| Current phase | E05 |
| Reviewed baseline | `b0f320f88f2dba060e27310f99a74b4f08729544` |
| Integrated source | E05 gate source digest `f3a010e151d61245b93ed86cd8463da644e708c41bf5148042b3e2054ea5820f` |
| Extension branch | `feat/code-family-extension` from the accepted surface baseline |
| Conda environment | `qec-decoder-sim`; Stim 1.16.0, PyMatching 2.4.0, pinned Relay and rsmf verified |
| Active agent ownership | E06-F drafts analysis and tests. E07-A prepares independent coverage and native audits. |
| Active smoke processes | None |
| Last verified extension phase | E05, 259 tests passed and both installed-wheel fixtures passed |
| Last published extension SHA | E04 `ef3d5b04eba5013247354369f4f76746568422d8` |
| Native Chromobius fork | `AKTKN/chromobius@1332b24387d3fca0fe9788201594ed6b0ae65345` published and installed, with original-prior API 1. |
| User acceptance | Not yet requested for the extension |

## Next action

Publish E05, then run the bounded family pilots and freeze the E06 execution revision.

## Controller ledger template

For each update record phase/state, current source identity, owned paths, running agents/processes, test result and evidence path, last remote-verified SHA, blockers, and the next concrete action. Do not put an expected result into a completed-result column.

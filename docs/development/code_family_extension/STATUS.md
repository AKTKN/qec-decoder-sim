# Code-family extension status

This file tracks the new extension. The accepted P08 surface status remains historical evidence in the repository.

| Field | Current value |
| --- | --- |
| State | E06_VERIFIED |
| Current phase | E06 |
| Reviewed baseline | `b0f320f88f2dba060e27310f99a74b4f08729544` |
| Integrated source | E06 gate source digest `42f29a2f790c64b11de6f76dfcd75d6d2018272a4b0b88b0c48c685d10bc4dc3` |
| Extension branch | `feat/code-family-extension` from the accepted surface baseline |
| Conda environment | `qec-decoder-sim`; Stim 1.16.0, PyMatching 2.4.0, pinned Relay and rsmf verified |
| Active agent ownership | E06-F handed back the completed analysis and tests. E07-A prepares independent coverage and native audits. |
| Active smoke processes | None |
| Last verified extension phase | E06, 270 tests passed and both real CLI pilots rendered and redrew |
| Last published extension SHA | E05 `bafa827be4f189206c05bd2139293f3741c08db9` |
| Native Chromobius fork | `AKTKN/chromobius@1332b24387d3fca0fe9788201594ed6b0ae65345` published and installed, with original-prior API 1. |
| User acceptance | Not yet requested for the extension |

## Next action

Publish the E06 execution revision and verify its remote SHA. Launch the two fixed-budget E07 runs at that revision.

## Controller ledger template

For each update record phase/state, current source identity, owned paths, running agents/processes, test result and evidence path, last remote-verified SHA, blockers, and the next concrete action. Do not put an expected result into a completed-result column.

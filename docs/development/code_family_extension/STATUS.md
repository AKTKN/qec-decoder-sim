# Code-family extension status

This file tracks the new extension. The accepted P08 surface status remains historical evidence in the repository.

| Field | Current value |
| --- | --- |
| State | `AWAITING_USER_REVIEW` |
| Current phase | E07 |
| Reviewed baseline | `b0f320f88f2dba060e27310f99a74b4f08729544` |
| Integrated source | Frozen E06 revision `7f179948b7623b6504a0e1cba055e908b026f43c` |
| Extension branch | `feat/code-family-extension` from the accepted surface baseline |
| Conda environment | `qec-decoder-sim`; Stim 1.16.0, PyMatching 2.4.0, pinned Relay and rsmf verified |
| Active agent ownership | None. E07-A handed back the independent audits. |
| Active smoke processes | None. Color committed 320,000 rows. BB committed 160,000 rows in durable generation 6. Both commands exited 0. |
| Last verified extension phase | E07, 240,000 physical shots, 480,000 rows, 48 cases and both rendered reports passed |
| Published report SHA | E07 `5dc16e871ffe3f071f6ce1d09ff9d0b0c1d992f1`, verified against `origin/feat/code-family-extension` |
| Native Chromobius fork | `AKTKN/chromobius@1332b24387d3fca0fe9788201594ed6b0ae65345` published and installed, with original-prior API 1. |
| User acceptance | Awaiting explicit approval of the new extension reports |

## Next action

Review the [superdense color report](../../../reports/superdense_memory_z_smoke/README.md)
and [Gong BB report](../../../reports/bb_memory_z_smoke/README.md). Record
`ACCEPTED` after explicit user approval of this extension.

## Controller ledger template

For each update record phase/state, current source identity, owned paths, running agents/processes, test result and evidence path, last remote-verified SHA, blockers, and the next concrete action. Do not put an expected result into a completed-result column.

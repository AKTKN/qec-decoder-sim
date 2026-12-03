# PBS and paper reproduction status

State: NOT_STARTED (template; replace with verified state during R00)

| Field | Value |
|---|---|
| Workstream | R00–R06 |
| Reviewed historical reference | `81672c938bb7dc2c7fd3cfa9223eb44c83d3a3ae` |
| Actual base / branch / remote | Pending R00 |
| Current phase / source identity | Pending |
| Conda prefix / Python / native pins | Pending |
| Active tasks and writable paths | Pending |
| Last phase gate / actual tests | Pending |
| Last remote verified SHA | Pending |
| Running local processes / PBS jobs / output paths | None known; verify |
| Blockers / next action | Audit actual checkout |

Keep a phase ledger (R00–R06), agent ownership ledger, and a decision ledger. Store detailed commands, actual exit code, timestamps, source hash before/after, environment fingerprint, test counts and skips, output hashes, review findings and remote verification in VERIFICATION_LOG.md or the existing evidence mechanism. Keep detailed logs out of Git if large. Track reference data source/license/hash and production run budget separately. Use explicit states: IN_PROGRESS, BLOCKED, READY_FOR_CLUSTER_PILOT, CLUSTER_PILOT_VERIFIED, REPRODUCTION_COMPLETE, AWAITING_USER_REVIEW, ACCEPTED. Never mark a planned action completed. Preserve the historical P08/E07 status files.

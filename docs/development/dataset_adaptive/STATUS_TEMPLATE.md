# Dataset/adaptive sampling workstream status

This is a template. Initialize `STATUS.md` at D00 from actual repository state, not expected results. Preserve root and prior workstream acceptance records.

| Field | Actual value |
|---|---|
| State | NOT_STARTED |
| Current phase | D00 |
| Actual base SHA / branch | TO_RECORD |
| Feature branch and remote | TO_RECORD |
| Conda prefix, Python and native pins | TO_RECORD |
| Frozen interface / format decisions | TO_RECORD |
| Active agents / ownership IDs | None |
| Active runs / store paths | None |
| Last verified phase | None |
| Last remote-verified SHA | TO_RECORD |
| Cluster execution | NOT_RUN |
| Next action | Inspect actual checkout and run baseline gates |

| Phase | State | Tests / evidence | Published SHA |
|---|---|---|---|
| D00 | NOT_STARTED | | |
| D01 | NOT_STARTED | | |
| D02 | NOT_STARTED | | |
| D03 | NOT_STARTED | | |
| D04 | NOT_STARTED | | |
| D05 | NOT_STARTED | | |
| D06 | NOT_STARTED | | |
| D07 | NOT_STARTED | | |

Record decisions in `DECISIONS.md`: ID, scope, original requirement, actual implementation choice, rationale, compatibility consequence, tests and reviewer. Record real verification in `VERIFICATION_LOG.md`: ID, command/cwd, source revision/hash, environment/native identities, start/end, exit status, counts/skips and reason, artifact/evidence path. Track ownership and handback so a new root agent can resume without relying on chat history. Do not claim phases or jobs completed without evidence. Use READY_FOR_CLUSTER_PILOT only after all local required gates pass. User acceptance, actual cluster pilot verification and production reproduction are separate gates.

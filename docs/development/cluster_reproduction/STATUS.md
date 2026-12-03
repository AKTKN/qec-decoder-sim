# PBS and paper reproduction status

| Field | Value |
| --- | --- |
| State | `IN_PROGRESS` |
| Workstream | R00–R06 |
| Current phase | R02 verified |
| Accepted base | `81672c938bb7dc2c7fd3cfa9223eb44c83d3a3ae` |
| Publication branch | `origin/feat/pbs-paper-reproduction` |
| Conda environment | `qec-decoder-sim`, CPython 3.12.16 |
| Running work | R02-A provider and R02-M Relay matrices, R03-P installed wheel preparation |
| PBS jobs | None |
| Last remote-verified SHA | R01 `8ca52e67f95573be85bf46d28c6160aec72e95f5` |

| Phase | Gate and publication |
| --- | --- |
| R00 | Published. 270 tests passed and no tests skipped. |
| R01 | Published. 37 primary records and 11 parser tests passed. |
| R02 | Verified. 308 tests passed, no skips, and 20 exact upstream Relay view comparisons. |
| R03 | Package and PBS launcher |
| R04 | Workflows and reference comparison |
| R05 | Installed-wheel pilots |
| R06 | Cluster handoff |

| Ownership | Scope |
| --- | --- |
| Root | Shared interfaces and tests, Conda, integration, evidence and Git |
| R02-M | Pinned Relay matrix conversion and native comparators |
| R02-A | Pinned Relay artifact provider and projection comparators |
| R03-P | Bootstrap, installed-wheel verification and package metadata |

The working tree already had edits to `scripts_shell/step1_generate_circuit.sh`,
a deletion of `simulation_method.md`, a generated BB circuit and two untracked
handoff kits. Tracked workstream documents live here. Test evidence is in
`build/reproduction/evidence/` and summarized in [the verification ledger](VERIFICATION_LOG.md).

Publish R02, then complete the installed-wheel and PBS gates.

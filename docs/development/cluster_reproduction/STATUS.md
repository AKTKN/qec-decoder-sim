# PBS and paper reproduction status

| Field | Value |
| --- | --- |
| State | `IN_PROGRESS` |
| Workstream | R00–R06 |
| Current phase | R04 verified |
| Accepted base | `81672c938bb7dc2c7fd3cfa9223eb44c83d3a3ae` |
| Publication branch | `origin/feat/pbs-paper-reproduction` |
| Conda environment | `qec-decoder-sim`, CPython 3.12.16 |
| Running work | R04 analyzer final verification and R05 pilot audit preparation |
| PBS jobs | None |
| Last remote-verified SHA | R03 `b102d2dad35a62ca15530b7cd49207c98ef7e81b` |

| Phase | Gate and publication |
| --- | --- |
| R00 | Published. 270 tests passed and no tests skipped. |
| R01 | Published. 37 primary records and 11 parser tests passed. |
| R02 | Published. 308 tests passed, no skips, and 20 exact upstream Relay view comparisons. |
| R03 | Published. 51 tests, isolated native wheel client, and local fake-PBS installed run passed. |
| R04 | Verified. 37 compiled primary arms, 27 tests, real reference reports and portable counts. |
| R05 | Installed-wheel pilots |
| R06 | Cluster handoff |

| Ownership | Scope |
| --- | --- |
| Root | Shared interfaces and tests, Conda, integration, evidence and Git |
| R04-A | Reference comparison and rsmf figures |
| R05-V | Independent installed-wheel pilot and checkpoint audit |
| R06-D | Cluster handoff documentation |

The working tree already had edits to `scripts_shell/step1_generate_circuit.sh`,
a deletion of `simulation_method.md`, a generated BB circuit and two untracked
handoff kits. Tracked workstream documents live here. Test evidence is in
`build/reproduction/evidence/` and summarized in [the verification ledger](VERIFICATION_LOG.md).

Publish R04 as the immutable executable revision, then run the installed-wheel pilots.

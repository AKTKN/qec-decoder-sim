# PBS and paper reproduction status

| Field | Value |
| --- | --- |
| State | `IN_PROGRESS` |
| Workstream | R00–R06 |
| Current phase | R03 verified |
| Accepted base | `81672c938bb7dc2c7fd3cfa9223eb44c83d3a3ae` |
| Publication branch | `origin/feat/pbs-paper-reproduction` |
| Conda environment | `qec-decoder-sim`, CPython 3.12.16 |
| Running work | Root integrates PBS and the installed-wheel gate. R04 analysis, R05 verifier and R06 draft are delegated. |
| PBS jobs | None |
| Last remote-verified SHA | R02 `ccabfb94ba7aa61857cf36375edec8ed3304d143` |

| Phase | Gate and publication |
| --- | --- |
| R00 | Published. 270 tests passed and no tests skipped. |
| R01 | Published. 37 primary records and 11 parser tests passed. |
| R02 | Published. 308 tests passed, no skips, and 20 exact upstream Relay view comparisons. |
| R03 | Verified. 51 tests, isolated native wheel client, and local fake-PBS installed run passed. |
| R04 | Workflows and reference comparison |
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

Publish R03, then verify the reproduction recipes and report pipeline.

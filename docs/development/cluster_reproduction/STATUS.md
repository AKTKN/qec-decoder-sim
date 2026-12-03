# PBS and paper reproduction status

| Field | Value |
| --- | --- |
| State | `IN_PROGRESS` |
| Workstream | R00–R06 |
| Current phase | R00 verified |
| Accepted base | `81672c938bb7dc2c7fd3cfa9223eb44c83d3a3ae` |
| Publication branch | `origin/feat/pbs-paper-reproduction` |
| Conda environment | `qec-decoder-sim`, CPython 3.12.16 |
| Running work | Three independent delegated work units for R01 sources and R03 packaging design |
| PBS jobs | None |
| Last remote-verified SHA | Base `81672c938bb7dc2c7fd3cfa9223eb44c83d3a3ae` on `origin/feat/code-family-extension` |

| Phase | Gate and publication |
| --- | --- |
| R00 | Verified. 270 tests passed and no tests skipped. |
| R01 | Source acquisition in progress |
| R02 | Opt-in provider and Relay converter |
| R03 | Package and PBS launcher |
| R04 | Workflows and reference comparison |
| R05 | Installed-wheel pilots |
| R06 | Cluster handoff |

| Ownership | Scope |
| --- | --- |
| Root | Shared interfaces and tests, Conda, integration, evidence and Git |
| R01-R | Relay and Gong/BP-LSD source audit and surface/BB reference files |
| R01-C | Color and Sparse Blossom source audit and reference files |
| R00-P | Independent packaging/environment audit and future R03 packaging draft |

The working tree already had edits to `scripts_shell/step1_generate_circuit.sh`,
a deletion of `simulation_method.md`, a generated BB circuit and two untracked
handoff kits. Tracked workstream documents live here. Test evidence is in
`build/reproduction/evidence/` and summarized in [the verification ledger](VERIFICATION_LOG.md).

Publish R00, then validate the pinned counts and circuit acquisition manifests.

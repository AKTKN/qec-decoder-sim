# PBS and paper reproduction status

| Field | Value |
| --- | --- |
| State | `READY_FOR_CLUSTER_PILOT` |
| Workstream | R00–R06 |
| Current phase | R06 published |
| Accepted base | `81672c938bb7dc2c7fd3cfa9223eb44c83d3a3ae` |
| Publication branch | `origin/feat/pbs-paper-reproduction` |
| Conda environment | `qec-decoder-sim`, CPython 3.12.16 |
| Running work | Local implementation, pilots and independent audits complete. Detailed evidence is in `build/reproduction/evidence/`. |
| PBS jobs | None |
| Frozen execution SHA | R04 `e07599674f8458418d9e87c494633ddc29fcf223` |
| Published handoff SHA | R06 `bba3215e4c0eb17b684d3967e0506cf480b34cab`, verified on `origin/feat/pbs-paper-reproduction` |

| Phase | Gate and publication |
| --- | --- |
| R00 | Published. 270 tests passed and no tests skipped. |
| R01 | Published. 37 primary records and 11 parser tests passed. |
| R02 | Published. 308 tests passed, no skips, and 20 exact upstream Relay view comparisons. |
| R03 | Published. 51 tests, isolated native wheel client, and local fake-PBS installed run passed. |
| R04 | Published. 37 compiled primary arms, 27 tests, real reference reports and portable counts. |
| R05 | Published. 377 required tests, four installed pilots, exact BB144 resume and all three independent figure audits. |
| R06 | Published. Exact cluster command blocks, safe checkout and wheel readback, plus all 22 case budgets. |

| Ownership | Scope |
| --- | --- |
| Root | Shared interfaces and tests, Conda, integration, evidence and Git |
| R04-A | Reference comparison and rsmf figures completed and handed back |
| R05-V | Independent installed-wheel pilot and checkpoint audit completed and handed back |
| R06-D | Cluster handoff documentation drafted and handed back |

The working tree already had edits to `scripts_shell/step1_generate_circuit.sh`,
a deletion of `simulation_method.md`, a generated BB circuit and two untracked
handoff kits. Tracked workstream documents live here. Test evidence is in
`build/reproduction/evidence/` and summarized in [the verification ledger](VERIFICATION_LOG.md).

Use the [cluster handoff](CLUSTER_HANDOFF.md) for user-controlled compute-node
pilots. Record actual scheduler, import, output and checkpoint evidence before
changing the state to `CLUSTER_PILOT_VERIFIED`. Full publication-budget runs
follow that gate.

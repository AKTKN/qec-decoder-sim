# Extension decisions and their authority

This ledger separates explicit user requirements from implementation choices made to satisfy them. Update it when local evidence changes a choice. Do not describe a newly proposed convention as if the user had separately approved it.

| ID | Decision | Basis / status |
| --- | --- | --- |
| E-D01 | Add superdense color and Gong BB standard providers, independent circuit/decoder objects, source audits, tests, smoke and plots | Explicit current user request |
| E-D02 | Keep the accepted prior LLR common cost; retain decoder-specific reference models | Explicit earlier user choices; unchanged |
| E-D03 | Reuse current factories, worker runtime, storage and readers; generalize preparation/configuration | Source review of completed implementation |
| E-D04 | Use pinned quantumlib Chromobius clorco/gen superdense CX generator and its own uniform profile | Implementation choice supported by existing lineage, source audit and native probes |
| E-D05 | Use Gong source commit05d6b1f, HZH=false, full canonical circuit, original schedule and ideal final readout | Source-specific implementation choice matching requested Gong lineage |
| E-D06 | Color d3/5/7/9; BB n72/144, nominal d6/12; rounds=d; inherited four p values and 10,000 shots | Requested sizes; explicit resolution of inherited setup and registered BB code distances |
| E-D07 | Required main cases use xyz and z_only for each designated decoder | Resolution of the inherited surface setup; both native color views passed finite probes |
| E-D08 | Chromobius common cost uses original merged Möbius graph priors, same matching solution as lifted observables | Implementation extension of the approved model-specific cost rule; not a raw-DEM cost claim |
| E-D09 | Create a minimal native Chromobius cost fork if needed; pin its build/embedded dependency pins | Existing user authorization for necessary external-package forks; stock API cannot satisfy exact prior-cost contract |
| E-D10 | Keep default raw error instructions separate after repeat expansion; no duplicate +=p | Existing platform contract, backed by concrete upstream approximation and factor-graph differences |
| E-D11 | BB main figure uses logical block survival normalization; retain block and per-observable counts | Source-specific implementation choice matching Gong IBM convention; avoids applying a single-bit formula to12-bit block failures |
| E-D12 | Separate catalog remains independent; introduce only serializable provider/artifact boundary and small built-in registry | Earlier project direction and current user request |
| E-D13 | Keep v1 readers, surface presets and accepted reports; use v2 provider configs and fresh extension result directories | Backward compatibility and provenance requirement |
| E-D14 | Reuse `qec-decoder-sim` Conda environment; root owns shared installs and Git; publish each verified phase | Existing user development instructions |

## Conditions requiring a new recorded decision

A different noise profile, generator/transpilation schedule, logical basis, round convention, DEM merge/flatten policy, common cost meaning, main smoke arm/budget, or failure metric changes the experiment and must be recorded before execution. Routine module naming and implementation details can be resolved by the controller without asking for new permission.

If a source update changes one of these scientific properties, either retain the audited pin or state and test the new variant. Do not silently use a moving upstream branch. No fork is required merely to package licensed generator source under a private namespace; a fork is appropriate when modifying the native dependency's internal cost interface.

- E01 uses `sampling.raw.dem` as the canonical v2 full model. The `xyz`
  decoder view shares that file and stores its map separately. Version 1
  keeps the existing artifact names and sampling identity. Legacy external
  factories retain access to the optional decomposition unless the factory
  declares its own `DecoderRequirements`.

- E02 packages only the pinned superdense generator's dependency closure
  under a private module. The historical generator path serves legacy
  callers. The E00 comparison verifies byte-identical full circuit and raw
  DEM results on the 16 common uniform-CX cases.

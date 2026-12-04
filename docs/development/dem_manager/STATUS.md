# DEM manager status

| Field | Value |
| --- | --- |
| State | INTEGRATED |
| Starting main | `cf17aaa89325b271b71d936b2982d4ad294d4046` |
| Feature tip merged | `7c07d4ece88798472121dac7e597e8b689581e52` |
| Main before integration | `d13771c857ef9f894a7c4e37e87c409b86ffb055` |
| Verified merge | `c8a57dc1ea92c037e73bc77ae07ce691e09a4868` |
| Merged wheel SHA-256 | `0662ef170328a67d55ac7300551fffa433b88fcd240a3a22825395fad898c90c` |
| Feature verification wheel source | `10f90d62e3e3b74f0376a5bb81d21d0d7fe26199` |
| Feature verification wheel SHA-256 | `6a6e06f1dde6a4801dd06f87300475cb8bb34e089458a6d726418a0bbb56b244` |
| Environment | `qec-decoder-sim`, CPython 3.12.16, isolated official Relay-BP 0.3.0 and stock Chromobius 1.1.1, shared source builds for historical checks |
| Compute-node execution | Outside this local workstream |
| User review | Merge authorized |

| Phase | Status |
| --- | --- |
| DM00 | Verified baseline, audit and continuation fixtures |
| DM01 | Verified standalone conversion and joint distribution |
| DM02 | Verified legacy API, pinned comparison and paper Relay |
| DM03 | Verified benchmark preparation and legacy continuation |
| DM04 | Verified native Relay and installed external consumer |
| DM05 | Verified 312 bounded native rows and adaptive continuation |
| DM06 | Verified source suites, release wheel and local simulated PBS |
| DM07 | Verified feature publication and handoff |

[Decisions](DECISIONS.md) · [Verification log](VERIFICATION_LOG.md)

[Handoff](HANDOFF.md) · [Test evidence](TEST_EVIDENCE.md) · [Pilot inventory](PILOT_INVENTORY.json)

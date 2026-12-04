# Extended decoder baseline

The starting platform revisions match their configured integration branch heads.

| Repository | Observed integration commit |
| --- | --- |
| Simulator | `54b73b3b49a66b92a6852f4bd59cad94788ef149` |
| Catalog | `06f02b22915da8e59ae7ab961a602fe740096f6f` |
| MERO consumer | `62e14eb447f1e4bd2966aafd907ec05fd09af43b` |

The source checkouts and previous datasets are preserved. Work proceeds on
feature branches descending from these commits. A focused baseline run in
Conda qec-decoder-sim passed 86 tests on the simulator and DEM manager,
including archived schema 1–3 continuation, platform inputs, MERO, registry,
and campaign tests. The stock Chromobius and accepted MERO overlays and the
original Relay compatibility binary supply the required native paths.

This host has CPython 3.12.16, Linux x86-64, glibc 2.35, GCC 11.4 and
Rust/Cargo 1.89. The shared Conda interpreter initially lacked the three new
native modules. Pinned source checkouts are staged privately. The PriorTilt
and BeamSearch source roots carry CC BY-NC-SA 4.0 and Tesseract carries
Apache-2.0. Use pinned local IonQ builds scoped for research, with the native
patch, notices, and compiled wheels outside the framework repositories.

The configured cluster alias timed out during SSH banner exchange. The
alternate configured alias rejected public-key authentication. Cluster jobs
remain pending a working route.

# Relay BB144 Z-memory reference

The exact [source CSV](raw/bicycle_bivariate_144_12_12_fine_ler_sweep.csv)
is from Müller et al., *Improved belief propagation is sufficient for
real-time decoding of quantum memory*. It retains all 70 rows from
`trmue/relay@5eb5b8fc61b2169066962ef90e4a6826024b5565` under the
included [Apache 2.0 license](raw/RELAY_LICENSE.txt).
[Paper](https://doi.org/10.48550/arXiv.2506.01779) · [Source](https://github.com/trmue/relay/tree/5eb5b8fc61b2169066962ef90e4a6826024b5565)

The reproduction selects the 10 Relay-BP Z-memory rows for BB144,
12 extraction rounds, p = .001, .002, .003, .004, and .005, and both
detector views. The selected rows have 22,230,000 decoder shots and zero
discards. The exact published circuits have 1,728 full and 936 Z
detectors, with the same 12 ordered Z observables in both views. The
notebook uses an undecomposed DEM in each view and Sinter counts a
failure when any observable prediction differs from the sampled truth.
Only the raw Z-memory records are selected. The notebook plot calls the
Sinter transform with `pieces=12` and `values=12`.
[Pinned notebook](https://github.com/trmue/relay/blob/5eb5b8fc61b2169066962ef90e4a6826024b5565/examples/BivariateBicycleCodeAnalysis.ipynb)

The standard Gong BB144 circuit has the same full detector count. In
the intrinsic serialized ordering its physical instruction stream,
detector measurement records, and ordered logical supports differ from
the Relay artifact. Gong's IBM notebook supplies the separate standard
Gong model and illustrates BP-OSD. The Hillmann et al. BP-LSD reference
files provide separate BB72 and BB144 context. All three relevant files
in Zenodo record 12548001 v1 are available under CC BY 4.0 and have verified
MD5 and SHA-256 digests in [sources.json](sources.json). These entries are
fetch-on-demand references for those decoders. The Relay source selection
contains BB144 only.
[Gong notebook](https://github.com/gongaa/SlidingWindowDecoder/blob/05d6b1f478f2b044effdc7477278647dfb99db07/IBM.ipynb) · [BP-LSD reference data](https://doi.org/10.5281/zenodo.12548001)

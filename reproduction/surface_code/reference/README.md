# Relay rotated surface Z-memory reference

The exact [source CSV](raw/rotated_surface_code_fine_ler_sweep.csv) is from
Müller et al., *Improved belief propagation is sufficient for real-time
decoding of quantum memory*. The snapshot is
`trmue/relay@5eb5b8fc61b2169066962ef90e4a6826024b5565`. The copy retains
all 70 rows under the included [Apache 2.0 license](raw/RELAY_LICENSE.txt).
[Paper](https://doi.org/10.48550/arXiv.2506.01779) · [Source](https://github.com/trmue/relay/tree/5eb5b8fc61b2169066962ef90e4a6826024b5565)

The reproduction uses 15 `rotated_surface_code_memory_Z` rows with
distance and rounds both 11, at p = .001, .002, .003, .004, and .005.
These rows have 33,345,000 decoder shots and zero discards. The three
arms are ordinary PyMatching on Z detectors, Relay-BP on Z detectors, and
Relay-BP on all detectors. The selected source row IDs and raw counts
anchor the comparison.

The paper's CX circuit uses circuit-level noise on Clifford gates,
preparation, idle qubits, and syndrome measurements, with ideal final
data readout. The pinned artifacts have 1,320 detectors, of which 720
respond to X faults on data qubits, and one Z logical observable.
The notebook requests a decomposed DEM after Z detector filtering and an
undecomposed DEM for the full Relay arm. Each detector filter preserves
the physical instructions and logical measurement records. The decoder
and reference counts use the source's endpoint logical mismatch rule.
[Pinned notebook](https://github.com/trmue/relay/blob/5eb5b8fc61b2169066962ef90e4a6826024b5565/examples/RotatedSurfaceCodeAnalysis.ipynb)

[sources.json](sources.json) identifies the acquired bytes, source paths,
checksums, and all five required circuit artifacts. The circuits and
notebook can be fetched into the ignored cache. The reference reconstructed
from this snapshot uses a pinned native environment. The historical
decoder and sampler versions are unknown.

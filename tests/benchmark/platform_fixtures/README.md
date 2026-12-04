# Historical compatibility fixtures

The archives capture schema 1 surface PyMatching, schema 2 BB72 Relay across
two detector views, and schema 3 surface matrix Relay and ordinary PyMatching.
The interrupted BB72 run has ten committed rows. The schema 3 store was captured
at 256 committed shots per case and has a 271-shot continuation oracle.
The original segments, manifests, and coordinator lock files remain in the
archives. The receipt records the file checksums, resolved science, and hashes of
sorted decoded rows, including exact cost values and typed metadata.

The fixtures were generated from commit
`fe73e92156543e6e566b48dbe2eb5cf004f11b3e` with Python 3.12.16, Stim 1.16.0,
PyMatching 2.4.0, Relay-BP 0.3.0, and PyArrow 26.0.1. Reproduction uses
`generate.py` with the historical checkout's `src` on `PYTHONPATH`.
The archives carry generated IDs for segments and the schema 3 dataset, so the
reproducibility check compares scientific rows rather than expecting identical
archive container bytes from a separate generation.

The positional `PreparedView` pickle originated at
`ab548e71034f02f7458d0dd035e20768a6c8b319`, before the matrix-model field
existed. It stores a two-detector, one-observable view with map `(1, 3)`,
raw DEM `error(0.125) D0 D1 L0`, and no decomposed DEM.

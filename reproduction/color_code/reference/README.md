# Superdense color-code reference counts

Gidney and Jones's Z-memory data come from the original Sinter collection
table, preserved as [raw/stats.csv](raw/stats.csv). The pinned snapshot is
`quantumlib/chromobius@c407dd3c8cbac1ace62dcf39d42b7df364461673`. The
[source manifest](sources.json) records the exact byte lengths, SHA-256
digests, Git blob IDs, and acquisition URLs. Redistribution uses the
[upstream Apache-2.0 license](raw/LICENSE). The accompanying recipe and
wrapper source files can be fetched using their pinned manifest entries.
[Paper](https://doi.org/10.48550/arXiv.2312.08813)

The selected rows have decoder `chromobius` and metadata
`c=superdense_color_code_Z`, `noise=uniform`, `gates=all`, and `r=4d`.
There are 117 rows, covering odd distances 3 through 19 and probabilities
0.0001, 0.0002, 0.0003, 0.0005, 0.0007, 0.001, 0.002, 0.003, 0.005,
0.006, 0.007, 0.008, and 0.01. The initial 12 cases use distances
3, 5, 7, and 9 at p=0.001, 0.002, and 0.003, with 440,512 achieved shots
and zero discards. Every selected row has an original Sinter task ID.

The upstream generator applies uniform depolarizing noise to the CX
schedule and tags it `gates=all`. The full detector view retains the X
and Z stabilizer annotations and the original single Z observable.
The input to the pinned Chromobius decoder is the strict raw detector
error model. The source collection requested up to 100,000,000 shots
or 1,000 errors. The achieved counts vary by case because Sinter collects
in batches and may exceed the target error count.
[Circuit generation](https://github.com/quantumlib/chromobius/blob/c407dd3c8cbac1ace62dcf39d42b7df364461673/tools/step1_generate_circuits.sh)
[Collection](https://github.com/quantumlib/chromobius/blob/c407dd3c8cbac1ace62dcf39d42b7df364461673/tools/step2_collect_stats.sh)

The endpoint count measures failure of the single logical Z observable.
The authors' per-round plots use the Sinter parity transformation with
`pieces=r` and `values=1` for the Z series. The source collection table
supplies the Z counts directly. Nineteen extended rows have endpoint
rates above one half, where the independent-round parity model leaves
its domain. Sinter defines a reflected extension for display on those
rows. The raw counts and rates remain the primary comparison.
[Plot script](https://github.com/quantumlib/chromobius/blob/c407dd3c8cbac1ace62dcf39d42b7df364461673/tools/step3_plot_stats.sh)

The count file first appeared in the 2023 preprint snapshot
`bb976be416d2723479f1149a58c4404243d41122`. At distance 3, the historical
generator and Sinter's decomposition-first extraction route reproduce the
three published task IDs at p=0.001, 0.002, and 0.003. For those cases the
decomposed DEM produces a different Möbius graph in the current decoder
from the strict raw DEM required here. The reproduction uses the pinned
generator and the Chromobius 1.1.1-based fork. The public task IDs do not
encode the native build, so describe the comparison as an artifact-based
reconstruction. [Initial source](https://github.com/quantumlib/chromobius/tree/bb976be416d2723479f1149a58c4404243d41122)
· [Native build](../../../docs/development/code_family_extension/CHROMOBIUS_BUILD.md)

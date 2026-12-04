# External DEM matrix client

This separate Python package registers
`qec_dem_matrix_example:create_decoder`. The adapter selects the empty
correction and records `example.syndrome_weight` as an unsigned 32-bit
count of triggered detectors in the input view.

With the feature build of `qec-decoder-sim` installed, install this example
package and run `python -m qec_dem_matrix_example` to build a small standalone
model. The [usage guide](../../docs/development/dem_manager/USAGE.md) shows
wheel installation, a run from outside the checkout, and model inspection.

[small.yaml](small.yaml) runs the example with native matrix Relay-BP and
PyMatching on the same 32 surface shots. The external adapter and matrix
Relay-BP use the same exact merged model. PyMatching uses its graph
decomposition from the same detector view.

[merged_bp.yaml](merged_bp.yaml) runs three Relay-BP cases on 64 BB72 Z-only
shots with the legacy raw input, an explicit unmerged matrix model, and an
exact merged matrix model. This second configuration needs only the
simulator and its native Relay dependency. Both configurations write to
`runs/dem_manager/` relative to the checkout.

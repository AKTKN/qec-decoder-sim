"""Use Relay-BP on a pinned color circuit, independently and in a benchmark run."""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import stim
import yaml

from qec_decoder_sim.benchmark import (
    CircuitSpec,
    DecoderSpec,
    ExperimentSpec,
    SamplingIdentity,
    ViewSpec,
    build_circuit,
    compile_decoder,
    decoder_requirements,
    open_run,
    prepare_circuit,
    run,
)
from qec_decoder_sim.benchmark.sampling import block_seed

_MODES = ("xyz", "z_only")


def decode_shared_block(circuit: CircuitSpec, sampling: SamplingIdentity):
    """Decode one physical block with both Relay views using the standalone API."""
    artifact = build_circuit(circuit)
    relay = DecoderSpec("relay_bp")
    prepared = prepare_circuit(
        artifact, tuple(ViewSpec(mode) for mode in _MODES), decoder_requirements(relay)
    )
    assert prepared.sample_model_hash == sampling.sample_model_hash
    dem = stim.DetectorErrorModel(prepared.sampling_model.raw_dem)
    sampler = dem.compile_sampler(seed=block_seed(sampling, 0))
    detectors, truth, _ = sampler.sample(sampling.block_size)
    decoded = {}
    for mode, view in prepared.views.items():
        decoder = compile_decoder(relay, view)
        decoded[mode] = decoder.decode_batch(detectors[:, view.detector_map])
    return truth, decoded


def run_external(config: Path, output: Path, *, wheel_probe: bool = False):
    source = yaml.safe_load(config.read_text(encoding="utf-8"))
    source["storage"]["path"] = str(output.resolve())
    if wheel_probe:
        source["experiment"]["circuit"]["parameters"]["distances"] = [3]
        source["sampling"]["shots_per_point"] = 32
        source.setdefault("execution", {})["cpus"] = 2
    spec = ExperimentSpec.from_mapping(source, base_dir=config.parent)
    result = open_run(run(spec).path)

    reference = {}
    for point in result.manifest["points"]:
        circuit = CircuitSpec(point["provider"], point["parameters"], point["provider_version"])
        assert circuit.provider == "builtin.superdense_color_memory"
        sampling = SamplingIdentity(**point["sampling_identity"])
        reference[point["sample_set_id"]] = decode_shared_block(circuit, sampling)

    rows = 0
    for mode in _MODES:
        for batch in result.iter_batches(decoder="relay_bp", mode=mode):
            truth, decoded = reference[batch.sample_set_id]
            expected = decoded[mode]
            # The bounded example fits one block per point. For longer runs,
            # this direct check covers the first block while the reader sees every row.
            stop = min(batch.shot_stop, len(truth))
            if batch.shot_start < stop:
                shot_ids = slice(batch.shot_start, stop)
                local_rows = slice(0, stop - batch.shot_start)
                np.testing.assert_array_equal(batch.actual_obs_value[local_rows], truth[shot_ids])
                np.testing.assert_array_equal(
                    batch.decoder.estimated_obs_value[local_rows],
                    expected.estimated_obs_value[shot_ids],
                )
                np.testing.assert_array_equal(
                    batch.decoder.correction_weight[local_rows],
                    expected.correction_weight[shot_ids],
                )
                assert batch.decoder.metadata.keys() == expected.metadata.keys()
                for name, values in batch.decoder.metadata.items():
                    np.testing.assert_array_equal(
                        values[local_rows], expected.metadata[name][shot_ids]
                    )
            rows += batch.count
    assert rows == len(spec.points) * len(_MODES) * spec.sampling.shots_per_point
    return result.path, rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    path, rows = run_external(args.config, args.output)
    print(f"Read {rows} Relay decoder rows from {path} and checked standalone decoding")


if __name__ == "__main__":
    main()

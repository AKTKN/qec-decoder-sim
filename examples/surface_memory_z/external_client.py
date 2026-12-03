"""Example external factory and its public-API client.

The demonstration decoder selects the empty correction and records the number
of triggered detectors. It is intended to show plugin integration.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import yaml

from qec_decoder_sim.benchmark import (
    CorrectionWeightSpec,
    DecoderBatch,
    DecoderDescriptor,
    ExperimentSpec,
    MetadataField,
    MetadataSchema,
    run,
)


class EmptyCorrectionDecoder:
    def __init__(self, view):
        self.num_observables = view.num_observables
        self.descriptor = DecoderDescriptor(
            CorrectionWeightSpec(
                "prior_log_odds_sum",
                "dem_mechanism",
                "raw_dem",
                view.model_hash,
            ),
            MetadataSchema(
                (
                    MetadataField(
                        "external.syndrome_weight", "uint32", description="Triggered detectors"
                    ),
                )
            ),
            batch_invariant=True,
        )

    def decode_batch(self, detectors):
        shots = len(detectors)
        return DecoderBatch(
            np.zeros((shots, self.num_observables), dtype=bool),
            np.zeros(shots, dtype=np.float64),
            {"external.syndrome_weight": detectors.sum(axis=1, dtype=np.uint32)},
        )


def create_decoder(view, parameters):
    if parameters:
        raise ValueError("The empty-correction example takes no parameters")
    return EmptyCorrectionDecoder(view)


def run_external(config: Path, output: Path):
    source = yaml.safe_load(config.read_text())
    source["storage"]["path"] = str(output.resolve())
    source["decoders"] = [
        {
            "id": "external",
            "adapter": "external_client:create_decoder",
            "metadata": ["external.syndrome_weight"],
        }
    ]
    result = run(ExperimentSpec.from_mapping(source, base_dir=config.parent))
    shots = 0
    for batch in result.iter_batches(decoder="external"):
        shots += batch.count
        column = batch.decoder.metadata["external.syndrome_weight"]
        assert column.dtype == np.uint32
        assert column.shape == (batch.count,)
    return result.path, shots


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("config", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    path, shots = run_external(args.config, args.output)
    print(f"Read {shots} external decoder rows from {path}")


if __name__ == "__main__":
    main()

from dataclasses import replace

import pytest

from qec_decoder_sim.benchmark.adapters import decoder_requirements
from qec_decoder_sim.benchmark.config import (
    PAPER_PROVIDER,
    PAPER_RELAY,
    ExperimentSpec,
)

SHA = "1" * 64


def configuration():
    return {
        "schema_version": 2,
        "experiment": {
            "name": "surface-paper",
            "circuit": {
                "provider": PAPER_PROVIDER,
                "provider_version": 1,
                "parameters": {
                    "family": "surface",
                    "p": 0.005,
                    "path": "../reference/author.stim",
                    "sha256": SHA,
                },
            },
        },
        "sampling": {"shots_per_point": 256, "root_seed": 952},
        "decoders": [
            {"id": "pymatching", "adapter": "pymatching", "views": ["z_only"]},
            {
                "id": "relay_bp",
                "adapter": PAPER_RELAY,
                "views": ["xyz", "z_only"],
                "parameters": {"input_dem": "raw", "alpha": 1.0, "stop_nconv": 5},
                "mode_overrides": {"z_only": {"input_dem": "decomposed"}},
            },
        ],
        "storage": {"path": "../outputs/case"},
    }


def test_family_metadata_and_config_relative_artifact(tmp_path):
    config = configuration()
    first = ExperimentSpec.from_mapping(config, base_dir=tmp_path / "clone-a/configs")
    second = ExperimentSpec.from_mapping(config, base_dir=tmp_path / "clone-b/configs")
    point = first.points[0]
    assert point.artifact_path == tmp_path / "clone-a/reference/author.stim"
    assert (point.n, point.k, point.distance, point.rounds) == (121, 1, 11, 11)
    assert first.science_id == second.science_id
    assert first.analysis.metric == "sinter_piece_error_per_round"
    assert "artifact_path" not in point.to_dict()
    with pytest.raises(ValueError, match="rounds"):
        replace(point, parameters={**point.parameters, "rounds": 12})
    for case, decomposed in zip(first.cases, (True, False, True), strict=True):
        assert decoder_requirements(case).decomposed is decomposed
    assert first.cases[1].parameters["stop_nconv"] == 5
    assert first.cases[0].parameters["enable_correlations"] is False


@pytest.mark.parametrize("field,value", [("family", "bb72"), ("sha256", "bad"), ("p", 1.1)])
def test_bad_pinned_artifact_settings(field, value):
    config = configuration()
    config["experiment"]["circuit"]["parameters"][field] = value
    with pytest.raises(ValueError):
        ExperimentSpec.from_mapping(config)


def test_no_implicit_relay_input_representation():
    config = configuration()
    config["decoders"][1]["parameters"].pop("input_dem")
    with pytest.raises(ValueError, match="input_dem"):
        ExperimentSpec.from_mapping(config)

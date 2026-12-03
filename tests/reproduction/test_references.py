import csv
import hashlib
import json

import pytest

from reproduction.common.references import (
    FAMILIES,
    ROOT,
    acquire,
    load_reference,
    parse_counts,
    probability,
    source_entries,
)


def test_pinned_primary_counts():
    surface, color, bb = (load_reference(family) for family in FAMILIES)
    assert tuple(len(rows) for rows in (surface, color, bb)) == (15, 117, 10)
    assert tuple(sum(row.primary for row in rows) for rows in (surface, color, bb)) == (15, 12, 10)
    assert (
        sum(row.shots for rows in (surface, color, bb) for row in rows if row.primary) == 56_015_512
    )
    assert all(row.discards == 0 for rows in (surface, color, bb) for row in rows)
    assert [
        row.errors
        for decoder, view in (("pymatching", "z_only"), ("relay_bp", "z_only"), ("relay_bp", "xyz"))
        for row in surface
        if (row.p, row.decoder, row.view) == ("0.001", decoder, view)
    ] == [2, 9, 5]
    assert [
        (row.d, row.rounds, row.shots, row.errors)
        for row in color
        if row.primary and row.p == "0.001"
    ] == [(3, 12, 37244, 1001), (5, 20, 34731, 1021), (7, 28, 88071, 1038), (9, 36, 217741, 1029)]
    assert [(row.view, row.shots, row.errors) for row in bb if row.p == "0.005"] == [
        ("xyz", 5000, 359),
        ("z_only", 5000, 205),
    ]


def test_tracked_normalization_is_current():
    for family in FAMILIES:
        path = ROOT / family / "reference/normalized.csv"
        with path.open(newline="", encoding="utf-8") as handle:
            tracked = list(csv.DictReader(handle))
        parsed = load_reference(family)
        assert [row["reference_id"] for row in tracked] == [row.reference_id for row in parsed]
        for row, expected in zip(tracked, parsed, strict=True):
            assert int(row["shots"]) == expected.shots
            assert int(row["errors"]) == expected.errors
            assert row["metadata_json"] == expected.metadata_json
            assert row["source_sha256"] == expected.source_sha256


def test_pinned_acquisition_and_mismatch(tmp_path):
    content = b"shots,errors\n11,1\n"
    entry = {
        "path": "cache/counts.csv",
        "url": "https://example.test/pin/counts.csv",
        "bytes": len(content),
        "sha256": hashlib.sha256(content).hexdigest(),
        "redistribute": False,
        "role": "counts",
    }
    manifest = tmp_path / "sources.json"
    manifest.write_text(json.dumps({"schema_version": 1, "files": [entry]}))
    assert source_entries(manifest) == [entry]
    with pytest.raises(FileNotFoundError, match="pinned source"):
        acquire(manifest, fetch=False)
    path = tmp_path / entry["path"]
    path.parent.mkdir()
    path.write_bytes(content)
    acquire(manifest, fetch=False)
    path.write_bytes(content.replace(b"11", b"12"))
    with pytest.raises(ValueError, match="checksum"):
        acquire(manifest, fetch=False)
    path.unlink()
    path.parent.rmdir()
    path.parent.symlink_to(tmp_path.parent)
    with pytest.raises(ValueError, match="leaves its reference directory"):
        acquire(manifest, fetch=False)


def test_reject_duplicate_scientific_key(tmp_path):
    path = ROOT / "surface_code/reference"
    source = next(e for e in source_entries(path / "sources.json") if e["role"] == "counts")
    text = (path / source["path"]).read_text()
    header, selected, *_ = text.splitlines()
    duplicate = tmp_path / "duplicate.csv"
    duplicate.write_text(f"{header}\n{selected}\n{selected}\n")
    with pytest.raises(ValueError, match="Duplicate reference"):
        parse_counts(duplicate, "surface_code", source["sha256"])


@pytest.mark.parametrize("invalid", [True, "nan", "1", "0", "-.001", "unknown"])
def test_decimal_probability_rejects_invalid(invalid):
    with pytest.raises(ValueError, match="Invalid probability"):
        probability(invalid)


def test_decimal_probability_normalizes_source_values():
    assert probability("0.0010") == probability("1e-3") == "0.001"

"""Acquire immutable inputs and normalize the three primary Sinter data sources."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from dataclasses import asdict, dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
FAMILIES = ("surface_code", "color_code", "bb_code")
FAMILY_CODES = {
    "surface_code": "rotated_surface_code_memory_Z",
    "color_code": "superdense_color_code_Z",
    "bb_code": "bicycle_bivariate_144_12_12_memory_Z",
}
RELAY_P = {"0.001", "0.002", "0.003", "0.004", "0.005"}
COLOR_P = {
    "0.0001",
    "0.0002",
    "0.0003",
    "0.0005",
    "0.0007",
    "0.001",
    "0.002",
    "0.003",
    "0.005",
    "0.006",
    "0.007",
    "0.008",
    "0.01",
}


def probability(value: object) -> str:
    try:
        number = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError(f"Invalid probability {value!r}") from exc
    if not number.is_finite() or not 0 < number < 1:
        raise ValueError(f"Invalid probability {value!r}")
    return format(number.normalize(), "f")


@dataclass(frozen=True)
class Reference:
    reference_id: str
    family: str
    code: str
    basis: str
    d: int
    rounds: int
    p: str
    decoder: str
    view: str
    shots: int
    errors: int
    discards: int
    strong_id: str
    source_row: int
    source_sha256: str
    metadata_json: str
    primary: bool

    @property
    def key(self) -> tuple:
        return self.d, self.rounds, self.p, self.decoder, self.view


def source_entries(manifest: Path) -> list[dict]:
    data = json.loads(manifest.read_text(encoding="utf-8"))
    if data["schema_version"] != 1 or not isinstance(data["files"], list):
        raise ValueError(f"Unsupported source manifest {manifest}")
    seen = set()
    for entry in data["files"]:
        name = entry["path"]
        path = Path(name)
        if (
            path.is_absolute()
            or ".." in path.parts
            or path.as_posix() != name
            or name in seen
            or not path.parts
            or urlsplit(entry["url"]).scheme != "https"
            or not re.fullmatch(r"[0-9a-f]{64}", entry["sha256"])
            or type(entry["bytes"]) is not int
            or entry["bytes"] <= 0
            or type(entry["redistribute"]) is not bool
        ):
            raise ValueError(f"Invalid or duplicate source record {name!r} in {manifest}")
        seen.add(name)
    return data["files"]


def check_source(data: bytes, entry: dict) -> None:
    if len(data) != entry["bytes"] or hashlib.sha256(data).hexdigest() != entry["sha256"]:
        raise ValueError(f"Source checksum or size differs for {entry['path']}")
    if "git_blob" in entry:
        blob = hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()
        if blob != entry["git_blob"]:
            raise ValueError(f"Source Git blob differs for {entry['path']}")


def _source_path(manifest: Path, entry: dict) -> Path:
    root = manifest.parent.resolve()
    path = (root / entry["path"]).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"Source path leaves its reference directory: {entry['path']}")
    return path


def acquire(manifest: Path, *, fetch: bool, roles: set[str] | None = None) -> None:
    for entry in source_entries(manifest):
        if roles is not None and entry.get("role") not in roles:
            continue
        path = _source_path(manifest, entry)
        if path.exists():
            check_source(path.read_bytes(), entry)
            continue
        if not fetch:
            raise FileNotFoundError(f"Missing pinned source {path}. Run the fetch command first.")
        with urlopen(entry["url"], timeout=90) as response:
            data = response.read(entry["bytes"] + 1)
        check_source(data, entry)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as handle:
            handle.write(data)


def _decoder_view(family: str, decoder: str, metadata: dict) -> tuple[str, str] | None:
    if family == "color_code":
        if (
            decoder == "chromobius"
            and metadata.get("noise") == "uniform"
            and metadata.get("gates") == "all"
        ):
            return decoder, "xyz"
        return None
    if decoder not in (("pymatching", "relay-bp") if family == "surface_code" else ("relay-bp",)):
        return None
    xyz = metadata["xyz"]
    if type(xyz) is not bool:
        raise ValueError("Relay CSV metadata.xyz must be boolean")
    if decoder == "pymatching" and xyz:
        return None
    return decoder.replace("-", "_"), "xyz" if xyz else "z_only"


def _reference(family: str, row: dict, source_row: int, sha256: str) -> Reference | None:
    metadata = json.loads(row["json_metadata"])
    color = family == "color_code"
    code = metadata.get("c" if color else "circuit")
    if code != FAMILY_CODES[family]:
        return None
    selection = _decoder_view(family, row["decoder"].strip(), metadata)
    if selection is None:
        return None
    decoder, view = selection
    d = metadata["d"]
    if type(d) is not int or (not color and d != (11 if family == "surface_code" else 12)):
        raise ValueError(f"Unexpected distance at line {source_row}")
    rounds = metadata["r"] if color or family == "bb_code" else d
    if type(rounds) is not int or rounds != (4 * d if color else d):
        raise ValueError(f"Unexpected rounds at line {source_row}")
    if family == "bb_code" and (metadata.get("n"), metadata.get("k")) != (144, 12):
        raise ValueError(f"Unexpected BB code dimensions at line {source_row}")
    p = probability(metadata["p"])
    if p not in (COLOR_P if color else RELAY_P):
        return None
    primary = not color or (d in (3, 5, 7, 9) and p in ("0.001", "0.002", "0.003"))
    shots, errors, discards = (int(row[field]) for field in ("shots", "errors", "discards"))
    if not 0 <= errors <= shots - discards or not 0 <= discards < shots:
        raise ValueError(f"Invalid endpoint counts at line {source_row}")
    if primary and discards:
        raise ValueError(f"Unexpected discards in a primary case at line {source_row}")
    strong_id = row["strong_id"].strip()
    if not re.fullmatch(r"[0-9a-f]{64}", strong_id):
        raise ValueError(f"Invalid Sinter strong ID at line {source_row}")
    prefix = family.removesuffix("_code")
    ident = f"{prefix}_d{d}_p{p.replace('.', 'p')}_{decoder}_{view}"
    return Reference(
        ident,
        family,
        code,
        "Z",
        d,
        rounds,
        p,
        decoder,
        view,
        shots,
        errors,
        discards,
        strong_id,
        source_row,
        sha256,
        json.dumps(metadata, sort_keys=True, separators=(",", ":")),
        primary,
    )


def parse_counts(path: Path, family: str, sha256: str) -> list[Reference]:
    if family not in FAMILIES:
        raise ValueError(f"Unknown reference family {family}")
    records = {}
    strong_ids = set()
    with path.open(newline="", encoding="utf-8") as stream:
        reader = csv.DictReader(stream)
        required = {"shots", "errors", "discards", "decoder", "strong_id", "json_metadata"}
        if not reader.fieldnames:
            raise ValueError(f"Missing Sinter CSV header {path}")
        reader.fieldnames = [field.strip() for field in reader.fieldnames]
        if len(set(reader.fieldnames)) != len(reader.fieldnames) or not required <= set(
            reader.fieldnames
        ):
            raise ValueError(f"Invalid Sinter CSV header {path}")
        for row in reader:
            if None in row or any(row[field] is None for field in required):
                raise ValueError(f"Invalid CSV row at line {reader.line_num}")
            record = _reference(family, row, reader.line_num, sha256)
            if record is None:
                continue
            if record.key in records or record.strong_id in strong_ids:
                raise ValueError(f"Duplicate reference key or strong ID {record.reference_id}")
            records[record.key] = record
            strong_ids.add(record.strong_id)
    return sorted(records.values(), key=lambda row: (row.d, Decimal(row.p), row.decoder, row.view))


def validate_grid(records: list[Reference], family: str) -> None:
    if family == "color_code":
        expected = {(d, 4 * d, p, "chromobius", "xyz") for d in range(3, 20, 2) for p in COLOR_P}
    else:
        d = 11 if family == "surface_code" else 12
        cases = [("relay_bp", "xyz"), ("relay_bp", "z_only")]
        if family == "surface_code":
            cases.append(("pymatching", "z_only"))
        expected = {(d, d, p, decoder, view) for p in RELAY_P for decoder, view in cases}
    if {row.key for row in records} != expected or len(records) != len(expected):
        raise ValueError(f"Selected count grid differs from the pinned {family} specification")
    expected_shots = {"surface_code": 33_345_000, "color_code": 440_512, "bb_code": 22_230_000}
    if sum(row.shots for row in records if row.primary) != expected_shots[family]:
        raise ValueError(f"Primary shot totals differ from the pinned {family} specification")


def load_reference(family: str, root: Path = ROOT) -> list[Reference]:
    manifest = root / family / "reference/sources.json"
    (source,) = [entry for entry in source_entries(manifest) if entry.get("role") == "counts"]
    path = _source_path(manifest, source)
    check_source(path.read_bytes(), source)
    rows = parse_counts(path, family, source["sha256"])
    validate_grid(rows, family)
    return rows


def _write_normalized(family: str) -> None:
    rows = [asdict(record) for record in load_reference(family)]
    output = ROOT / family / "reference/normalized.csv"
    with output.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(f"{family}: {len(rows)} reference cases, {sum(row['primary'] for row in rows)} primary")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("normalize", "verify", "fetch"))
    parser.add_argument("--family", choices=FAMILIES, action="append")
    parser.add_argument(
        "--role", action="append", help="Restrict fetch or verify to these file roles"
    )
    arguments = parser.parse_args()
    for family in arguments.family or FAMILIES:
        if arguments.action == "normalize":
            _write_normalized(family)
        else:
            manifest = ROOT / family / "reference/sources.json"
            acquire(
                manifest,
                fetch=arguments.action == "fetch",
                roles=None if arguments.role is None else set(arguments.role),
            )


if __name__ == "__main__":
    main()

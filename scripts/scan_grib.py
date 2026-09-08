#!/usr/bin/env python3
"""Scan GRIB headers without decoding field values."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

import eccodes


HEADER_KEYS = (
    "edition", "centre", "dataType", "shortName", "paramId", "typeOfLevel", "level",
    "topLevel", "bottomLevel", "dataDate", "dataTime", "forecastTime", "stepRange",
    "stepType", "startStep", "endStep", "lengthOfTimeRange", "number",
    "perturbationNumber", "numberOfForecastsInEnsemble", "gridType", "Ni", "Nj",
    "scanningMode", "packingType", "latitudeOfFirstGridPointInDegrees",
    "longitudeOfFirstGridPointInDegrees", "latitudeOfLastGridPointInDegrees",
    "longitudeOfLastGridPointInDegrees",
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _get(handle: int, key: str) -> Any:
    try:
        return eccodes.codes_get(handle, key)
    except (eccodes.KeyValueNotFoundError, eccodes.WrongTypeError):
        return None


def scan_grib(path: Path) -> dict[str, Any]:
    """Return deterministic metadata for *path*, never calling ``codes_get_values``."""
    messages: list[dict[str, Any]] = []
    with path.open("rb") as stream:
        ordinal = 0
        while (handle := eccodes.codes_grib_new_from_file(stream)) is not None:
            try:
                header = {key: _get(handle, key) for key in HEADER_KEYS}
                messages.append({"ordinal": ordinal, "header": header})
                ordinal += 1
            finally:
                eccodes.codes_release(handle)
    return {
        "file": path.name,
        "sha256": sha256(path),
        "size_bytes": path.stat().st_size,
        "message_count": len(messages),
        "header_keys": list(HEADER_KEYS),
        "messages": messages,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--output", type=Path, help="write JSON instead of stdout")
    args = parser.parse_args()
    result = json.dumps(scan_grib(args.path), ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.write_text(result, encoding="utf-8")
    else:
        print(result, end="")


if __name__ == "__main__":
    main()

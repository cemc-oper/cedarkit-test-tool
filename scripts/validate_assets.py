#!/usr/bin/env python3
"""Build or check a deterministic manifest against an IFS asset contract."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import jsonschema
import yaml

from scan_grib import scan_grib


ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = ROOT / "schemas" / "manifest-v1.schema.json"


class ContractError(ValueError):
    """A file does not meet the declared contract."""


def _unique(values: list[Any]) -> list[Any]:
    return sorted(set(values), key=lambda value: (value is not None, type(value).__name__, value))


def _header_values(scan: dict[str, Any], key: str) -> list[Any]:
    return _unique([message["header"].get(key) for message in scan["messages"]])


def _bbox(header: dict[str, Any]) -> dict[str, float | None]:
    return {
        "lon_min": header["longitudeOfFirstGridPointInDegrees"],
        "lon_max": header["longitudeOfLastGridPointInDegrees"],
        "lat_min": header["latitudeOfLastGridPointInDegrees"],
        "lat_max": header["latitudeOfFirstGridPointInDegrees"],
    }


def _asset_manifest(variant: str, spec: dict[str, Any], scan: dict[str, Any], contract: dict[str, Any]) -> dict[str, Any]:
    first = scan["messages"][0]["header"]
    domain = contract.get("domains", {}).get(spec.get("domain"), {})
    run = spec["run"]
    return {
        "variant": variant,
        "file": scan["file"],
        "sha256": scan["sha256"],
        "size_bytes": scan["size_bytes"],
        "message_count": scan["message_count"],
        "model": contract["source"]["model"],
        "run": {"date": run["date"], "time": run["time"]},
        "stream": run["stream"],
        "data_types": _header_values(scan, "dataType"),
        "members": _header_values(scan, "number"),
        "parameters": _header_values(scan, "shortName"),
        "levels": _header_values(scan, "level"),
        "steps": _header_values(scan, "forecastTime"),
        "step_types": _header_values(scan, "stepType"),
        "time_ranges": _header_values(scan, "lengthOfTimeRange"),
        "grid_type": first["gridType"],
        "bbox": domain.get("bbox", _bbox(first)),
        "shape": [first["Nj"], first["Ni"]],
        "scan_direction": first["scanningMode"],
        "source_requests": spec.get("requests", spec.get("request", {})),
        "used_by_pages": [],
        "used_by_tests": [],
        "message_ordering": contract["sorting"][variant],
    }


def build_manifest(contract: dict[str, Any], assets_dir: Path, dataset_version: str, generator_commit: str, generated_at: str) -> dict[str, Any]:
    assets = {}
    for variant, spec in contract["assets"].items():
        path = assets_dir / spec["file"]
        if not path.is_file():
            continue
        scan = scan_grib(path)
        validate_asset(variant, spec, scan, contract)
        assets[variant] = _asset_manifest(variant, spec, scan, contract)
    if not assets:
        raise ContractError(f"no contract assets found in {assets_dir}")
    source = contract["source"]
    return {
        "schema_version": 1,
        "dataset_version": dataset_version,
        "generated_at": generated_at,
        "generator_commit": generator_commit,
        "source": source["name"],
        "source_url": "https://www.ecmwf.int/en/forecasts/datasets/open-data",
        "license": source["license"],
        "attribution": source["attribution"],
        "modified": source["modified"],
        "assets": assets,
    }


def _expected_messages(variant: str, spec: dict[str, Any], scan: dict[str, Any]) -> None:
    expected = spec.get("messages")
    if not expected:
        return
    actual = [message["header"] for message in scan["messages"]]
    if len(actual) != len(expected):
        raise ContractError(f"{variant}: expected {len(expected)} message identities, got {len(actual)}")
    identity_keys = ("shortName", "typeOfLevel", "level", "forecastTime", "endStep", "lengthOfTimeRange", "stepType", "number", "dataType")
    seen: set[tuple[Any, ...]] = set()
    for ordinal, (want, got) in enumerate(zip(expected, actual)):
        identity = tuple(got[key] for key in identity_keys)
        if identity in seen:
            raise ContractError(f"{variant}: duplicate message identity at message {ordinal}: {identity!r}")
        seen.add(identity)
        for key, value in want.items():
            if got.get(key) != value:
                raise ContractError(f"{variant}: message {ordinal} {key}: expected {value!r}, got {got.get(key)!r}")


def validate_asset(variant: str, spec: dict[str, Any], scan: dict[str, Any], contract: dict[str, Any]) -> None:
    if scan["message_count"] != spec["expected_message_count"]:
        raise ContractError(f"{variant}: expected {spec['expected_message_count']} messages, got {scan['message_count']}")
    if scan["size_bytes"] > spec["size_budget_bytes"]:
        raise ContractError(f"{variant}: {scan['size_bytes']} bytes exceeds budget {spec['size_budget_bytes']}")
    headers = [message["header"] for message in scan["messages"]]
    run = spec["run"]
    domain = contract.get("domains", {}).get(spec.get("domain"), {})
    expected_bbox = domain.get("bbox")
    expected_shape = domain.get("expected_shape")
    expected_scanning_mode = domain.get("scanning_mode")
    for ordinal, header in enumerate(headers):
        if (header["dataDate"], header["dataTime"] // 100 if header["dataTime"] is not None else None) != (run["date"], run["time"]):
            raise ContractError(f"{variant}: message {ordinal} run does not match {run['date']} {run['time']:02d}Z")
        if header["gridType"] != "regular_ll":
            raise ContractError(f"{variant}: message {ordinal} gridType must be regular_ll, got {header['gridType']!r}")
        if expected_bbox and _bbox(header) != expected_bbox:
            raise ContractError(f"{variant}: message {ordinal} bbox: expected {expected_bbox!r}, got {_bbox(header)!r}")
        if expected_shape and [header["Nj"], header["Ni"]] != expected_shape:
            raise ContractError(f"{variant}: message {ordinal} shape: expected {expected_shape!r}, got {[header['Nj'], header['Ni']]!r}")
        if expected_scanning_mode is not None and header["scanningMode"] != expected_scanning_mode:
            raise ContractError(f"{variant}: message {ordinal} scanningMode: expected {expected_scanning_mode!r}, got {header['scanningMode']!r}")
    _expected_messages(variant, spec, scan)
    semantics = spec.get("member_semantics")
    if semantics:
        control_data_type = semantics.get("control_data_type")
        perturbed_data_type = semantics.get("perturbed_data_type", semantics.get("required_data_type"))
        controls = [header for header in headers if header["dataType"] == control_data_type]
        perturbed = [header for header in headers if header["dataType"] == perturbed_data_type]
        if control_data_type is not None:
            if len(controls) != semantics["control_message_count"]:
                raise ContractError(f"{variant}: expected {semantics['control_message_count']} control messages, got {len(controls)}")
            if any(header["number"] is not None for header in controls):
                raise ContractError(f"{variant}: control messages must not have a member number")
        if len(perturbed) != len(headers) - len(controls):
            raise ContractError(f"{variant}: unexpected ensemble data type")
        for ordinal, header in enumerate(headers):
            if header["dataType"] == control_data_type:
                continue
            if header["dataType"] != perturbed_data_type:
                raise ContractError(f"{variant}: message {ordinal} dataType is not {perturbed_data_type!r}")
            if header["number"] != header[semantics["cross_check_key"]]:
                raise ContractError(f"{variant}: message {ordinal} number and {semantics['cross_check_key']} differ")
        if _unique([header["number"] for header in perturbed]) != semantics["required_member_values"]:
            raise ContractError(f"{variant}: members must be {semantics['required_member_values']!r}")
    if spec.get("layer_semantics"):
        for ordinal, header in enumerate(headers):
            if header["topLevel"] is None or header["bottomLevel"] is None or header["topLevel"] >= header["bottomLevel"]:
                raise ContractError(f"{variant}: message {ordinal} has invalid layer bounds {header['topLevel']!r}–{header['bottomLevel']!r}")


def validate_manifest(manifest: dict[str, Any], schema: dict[str, Any]) -> None:
    validator = jsonschema.Draft202012Validator(schema, format_checker=jsonschema.Draft202012Validator.FORMAT_CHECKER)
    errors = sorted(validator.iter_errors(manifest), key=lambda error: list(error.absolute_path))
    if errors:
        error = errors[0]
        location = "/".join(map(str, error.absolute_path)) or "<root>"
        raise ContractError(f"manifest schema at {location}: {error.message}")


def validate_manifest_files(manifest: dict[str, Any], contract: dict[str, Any], assets_dir: Path) -> None:
    """Validate every manifest file against its contract and digest."""
    for variant, asset in manifest["assets"].items():
        spec = contract["assets"].get(variant)
        if spec is None:
            raise ContractError(f"manifest: unknown asset {variant!r}")
        scan = scan_grib(assets_dir / asset["file"])
        validate_asset(variant, spec, scan, contract)
        if asset["sha256"] != scan["sha256"]:
            raise ContractError(f"{variant}: manifest checksum differs from file")


def _canonical_json(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--contract", type=Path, required=True)
    parser.add_argument("--assets-dir", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--dataset-version", default="candidate")
    parser.add_argument("--generator-commit", default="unknown")
    parser.add_argument("--generated-at", default="1970-01-01T00:00:00Z", help="UTC RFC3339; pass the release build time")
    parser.add_argument("--check", action="store_true", help="validate an existing manifest without writing")
    args = parser.parse_args()
    contract = yaml.safe_load(args.contract.read_text(encoding="utf-8"))
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    if contract.get("contract_schema_version") != 1:
        raise SystemExit("contract: unsupported contract_schema_version")
    if args.check:
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        validate_manifest(manifest, schema)
        validate_manifest_files(manifest, contract, args.assets_dir)
        print(f"validated {len(manifest['assets'])} asset(s): {args.manifest}")
        return
    manifest = build_manifest(contract, args.assets_dir, args.dataset_version, args.generator_commit, args.generated_at)
    validate_manifest(manifest, schema)
    args.manifest.write_text(_canonical_json(manifest), encoding="utf-8")
    print(f"wrote {len(manifest['assets'])} asset(s): {args.manifest}")


if __name__ == "__main__":
    try:
        main()
    except ContractError as error:
        print(f"validation failed: {error}", file=sys.stderr)
        raise SystemExit(2) from error

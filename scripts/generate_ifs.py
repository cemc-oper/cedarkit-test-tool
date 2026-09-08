#!/usr/bin/env python3
"""Generate declared, frozen ECMWF IFS Open Data GRIB2 assets."""
from __future__ import annotations

import argparse
import json
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import eccodes
import numpy as np

from scan_grib import scan_grib
from validate_assets import build_manifest, validate_asset, validate_manifest

ASSET_SPECS = {
    "core": {"file": "ifs_eastasia_2026090712_f024.grib2", "run": {"date": 20260907, "time": 12, "stream": "oper", "type": "fc"}, "domain": "eastasia", "expected_message_count": 11, "size_budget_bytes": 2_000_000, "requests": [{"levtype": "sfc", "parameters": ["2t", "2d", "10u", "10v", "msl", "tp"], "steps": [24]}, {"levtype": "pl", "parameters": ["gh", "t", "u", "v"], "levelist": [500, 850], "steps": [24], "levels": {"gh": [500], "t": [500, 850], "u": [850], "v": [850]}}], "sorting": "request_order"},
    "global": {"file": "ifs_global_2026090712_f024.grib2", "run": {"date": 20260907, "time": 12, "stream": "oper", "type": "fc"}, "domain": "global", "expected_message_count": 1, "size_budget_bytes": 2_000_000, "requests": [{"levtype": "sfc", "parameters": ["2t"], "steps": [24]}], "sorting": "request_order"},
    "time": {"file": "ifs_time_docdomain_2026090712.grib2", "run": {"date": 20260907, "time": 12, "stream": "oper", "type": "fc"}, "domain": "docdomain", "expected_message_count": 7, "size_budget_bytes": 3_000_000, "requests": [{"levtype": "sfc", "parameters": ["2t"], "steps": [0, 6, 12, 24]}, {"levtype": "sfc", "parameters": ["tp"], "steps": [6, 12, 24]}], "sorting": ["shortName", "forecastTime"]},
    "ensemble": {"file": "ifs_ensemble_docdomain_2026090700.grib2", "run": {"date": 20260907, "time": 0, "stream": "oper", "type": "fc"}, "domain": "docdomain", "expected_message_count": 42, "size_budget_bytes": 3_000_000, "requests": [{"levtype": "sfc", "parameters": ["2t"], "steps": [0, 24]}, {"run": {"stream": "enfo", "type": "pf"}, "levtype": "sfc", "parameters": ["2t"], "steps": [0, 24], "number": list(range(1, 21))}], "sorting": ["forecastTime", "number"], "member_semantics": {"control_data_type": "fc", "control_message_count": 2, "perturbed_data_type": "pf", "required_member_values": list(range(1, 21)), "cross_check_key": "perturbationNumber"}},
    "layers": {"file": "ifs_layers_docdomain_2026090712.grib2", "run": {"date": 20260907, "time": 12, "stream": "oper", "type": "fc"}, "domain": "docdomain", "expected_message_count": 2, "size_budget_bytes": 3_000_000, "requests": [{"levtype": "sol", "parameters": ["sot"], "levelist": [1, 2], "steps": [0]}], "sorting": ["level"], "layer_semantics": {"bounds_units": "m"}},
}
DOMAINS = {"eastasia": {"bbox": {"lon_min": 60.0, "lon_max": 150.0, "lat_min": 0.0, "lat_max": 60.0}, "expected_shape": [241, 361], "scanning_mode": 0}, "docdomain": {"bbox": {"lon_min": 100.0, "lon_max": 130.0, "lat_min": 20.0, "lat_max": 50.0}, "expected_shape": [121, 121], "scanning_mode": 0}, "global": {"bbox": {"lon_min": 180.0, "lon_max": 179.75, "lat_min": -90.0, "lat_max": 90.0}, "expected_shape": [721, 1440], "scanning_mode": 0}}


def iter_messages(path):
    with Path(path).open("rb") as stream:
        while (handle := eccodes.codes_grib_new_from_file(stream)) is not None:
            yield handle


def crop_message(handle, bbox):
    if eccodes.codes_get(handle, "gridType") != "regular_ll": raise ValueError("crop only supports regular_ll grids")
    lon0, lat0 = eccodes.codes_get(handle, "longitudeOfFirstGridPointInDegrees"), eccodes.codes_get(handle, "latitudeOfFirstGridPointInDegrees")
    ni, nj, di, dj = eccodes.codes_get(handle, "Ni"), eccodes.codes_get(handle, "Nj"), eccodes.codes_get(handle, "iDirectionIncrementInDegrees"), eccodes.codes_get(handle, "jDirectionIncrementInDegrees")
    j0, j1 = round((lat0 - bbox["lat_max"]) / dj), round((lat0 - bbox["lat_min"]) / dj); i0 = round(((bbox["lon_min"] - lon0) % 360) / di); ni_out = round((bbox["lon_max"] - bbox["lon_min"]) / di) + 1
    if not (0 <= j0 <= j1 < nj and ni_out <= ni): raise ValueError(f"bbox {bbox!r} outside {ni}x{nj} grid")
    data = eccodes.codes_get_values(handle).reshape(nj, ni)[j0:j1 + 1, :][:, (i0 + np.arange(ni_out)) % ni]
    for key, value in (("Ni", ni_out), ("Nj", j1-j0+1), ("latitudeOfFirstGridPointInDegrees", bbox["lat_max"]), ("latitudeOfLastGridPointInDegrees", bbox["lat_min"]), ("longitudeOfFirstGridPointInDegrees", bbox["lon_min"]), ("longitudeOfLastGridPointInDegrees", bbox["lon_max"])): eccodes.codes_set(handle, key, value)
    eccodes.codes_set_values(handle, data.ravel())


def _matches(handle, request):
    name = eccodes.codes_get(handle, "shortName")
    return name in request["parameters"] and ("levels" not in request or eccodes.codes_get(handle, "level") in request["levels"].get(name, ()))


def _get(handle, key):
    try: return eccodes.codes_get(handle, key)
    except (eccodes.KeyValueNotFoundError, eccodes.WrongTypeError): return None


def _request_run(spec, request):
    return {**spec["run"], **request.get("run", {})}


def _retrieve(client, spec, request, target):
    run = _request_run(spec, request); query = {"date": run["date"], "time": run["time"], "stream": run["stream"], "type": run["type"], "levtype": request["levtype"], "param": request["parameters"], "step": request["steps"], "target": str(target)}
    for key in ("levelist", "number"):
        if key in request: query[key] = request[key]
    client.retrieve(**query)


def _check_reuse(path, spec, request):
    run = _request_run(spec, request); scan = scan_grib(path)
    if not scan["messages"]: raise ValueError(f"reused file {path} has no GRIB messages")
    for message in scan["messages"]:
        h = message["header"]
        if (h["dataDate"], h["dataTime"] // 100) != (run["date"], run["time"]): raise ValueError(f"reused file {path} does not match pinned run")
    available = {(message["header"]["shortName"], message["header"]["endStep"]) for message in scan["messages"]}
    missing = {(parameter, step) for parameter in request["parameters"] for step in request["steps"]} - available
    if missing: raise ValueError(f"reused file {path} does not satisfy request; missing {sorted(missing)!r}")


def write_asset(raw_files, spec, target):
    records = []; bbox = None if spec["domain"] == "global" else DOMAINS[spec["domain"]]["bbox"]
    for request, raw in zip(spec["requests"], raw_files):
        for handle in iter_messages(raw):
            try:
                if not _matches(handle, request): continue
                if bbox: crop_message(handle, bbox)
                h = {key: _get(handle, key) for key in ("shortName", "forecastTime", "number", "level")}; records.append((h, eccodes.codes_get_message(handle)))
            finally: eccodes.codes_release(handle)
    if spec["sorting"] != "request_order": records.sort(key=lambda item: tuple(-1 if item[0][key] is None else item[0][key] for key in spec["sorting"]))
    with target.open("wb") as stream:
        for _, message in records: stream.write(message)


def _contract(selected):
    assets = {name: {**ASSET_SPECS[name], "request": ASSET_SPECS[name]["requests"], "messages": []} for name in selected}
    return {"contract_schema_version": 1, "source": {"name": "ECMWF IFS Open Data", "model": "ifs", "license": "CC-BY-4.0", "attribution": "ECMWF", "modified": True}, "domains": DOMAINS, "sorting": {name: ([] if ASSET_SPECS[name]["sorting"] == "request_order" else ASSET_SPECS[name]["sorting"]) for name in selected}, "assets": assets}


def generate(selected, output_dir, full_file=None, pl_file=None, manifest=None):
    output_dir.mkdir(parents=True, exist_ok=True); contract = _contract(selected)
    from ecmwf.opendata import Client
    with tempfile.TemporaryDirectory(dir=output_dir, prefix=".generate-") as temp_dir:
        temp = Path(temp_dir); built = []
        for name in selected:
            spec = ASSET_SPECS[name]; raws = []
            for index, request in enumerate(spec["requests"]):
                raw = temp / f"{name}-{index}.grib2"; reused = full_file if index == 0 and full_file else (pl_file if request["levtype"] == "pl" and pl_file else None)
                if reused: _check_reuse(reused, spec, request); shutil.copyfile(reused, raw)
                else: _retrieve(Client(), spec, request, raw)
                raws.append(raw)
            candidate = temp / spec["file"]; write_asset(raws, spec, candidate); validate_asset(name, contract["assets"][name], scan_grib(candidate), contract); built.append((name, candidate))
        for name, candidate in built: candidate.replace(output_dir / ASSET_SPECS[name]["file"])
        if manifest:
            value = build_manifest(contract, output_dir, "candidate", "unknown", datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")); schema = json.loads((Path(__file__).parents[1] / "schemas/manifest-v1.schema.json").read_text()); validate_manifest(value, schema); manifest.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")
    return [output_dir / ASSET_SPECS[name]["file"] for name in selected]


def main():
    parser = argparse.ArgumentParser(description=__doc__); group = parser.add_mutually_exclusive_group(); group.add_argument("--asset", choices=ASSET_SPECS); group.add_argument("--all", action="store_true"); parser.add_argument("--output-dir", type=Path, default=Path("build")); parser.add_argument("--full-file", type=Path); parser.add_argument("--pl-file", type=Path); parser.add_argument("--manifest", type=Path)
    args = parser.parse_args(); selected = list(ASSET_SPECS if args.all else (args.asset or "core",))
    for path in generate(selected, args.output_dir, args.full_file, args.pl_file, args.manifest): print(f"{scan_grib(path)['sha256']}  {path.name}")


if __name__ == "__main__": main()

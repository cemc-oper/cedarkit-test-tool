import importlib.util
import json
import sys
from pathlib import Path

import eccodes
import pytest


ROOT = Path(__file__).resolve().parents[1]


def load_script(name):
    path = ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


scan_grib = load_script("scan_grib")
validate_assets = load_script("validate_assets")


def write_grib(path, *, level=1, top=0, bottom=1, number=None, data_type=None, forecast_time=0):
    handle = eccodes.codes_grib_new_from_samples("regular_ll_sfc_grib2")
    try:
        for key, value in {
            "dataDate": 20260907,
            "dataTime": 1200,
            "forecastTime": forecast_time,
            "typeOfLevel": "surface",
            "level": level,
            "shortName": "2t",
        }.items():
            eccodes.codes_set(handle, key, value)
        if top is not None:
            eccodes.codes_set(handle, "topLevel", top)
            eccodes.codes_set(handle, "bottomLevel", bottom)
        if number is not None:
            eccodes.codes_set(handle, "number", number)
            eccodes.codes_set(handle, "perturbationNumber", number)
        if data_type is not None:
            eccodes.codes_set(handle, "dataType", data_type)
        with path.open("ab") as stream:
            eccodes.codes_write(handle, stream)
    finally:
        eccodes.codes_release(handle)


def contract(file_name="fixture.grib2"):
    return {
        "contract_schema_version": 1,
        "source": {"name": "fixture", "model": "ifs", "license": "CC-BY-4.0", "attribution": "fixture", "modified": True},
        "domains": {"docdomain": {}},
        "sorting": {"time": ["shortName", "forecastTime"]},
        "assets": {
            "time": {
                "file": file_name,
                "run": {"date": 20260907, "time": 12, "stream": "oper", "type": "fc"},
                "domain": "docdomain",
                "request": {"levtype": "sfc", "parameters": ["2t"], "steps": [0]},
                "expected_message_count": 1,
                "size_budget_bytes": 1000000,
                "messages": [{"shortName": "2t", "forecastTime": 0, "stepType": "instant"}],
            }
        },
    }


def test_scan_is_header_only(tmp_path, monkeypatch):
    path = tmp_path / "fixture.grib2"
    write_grib(path)
    monkeypatch.setattr(scan_grib.eccodes, "codes_get_values", lambda *_: pytest.fail("values decoded"))
    result = scan_grib.scan_grib(path)
    assert result["message_count"] == 1
    assert result["messages"][0]["header"]["shortName"] == "2t"


def test_manifest_is_deterministic_and_checks_checksum(tmp_path):
    path = tmp_path / "fixture.grib2"
    write_grib(path)
    first = validate_assets.build_manifest(contract(), tmp_path, "test", "commit", "2026-09-08T00:00:00Z")
    second = validate_assets.build_manifest(contract(), tmp_path, "test", "commit", "2026-09-08T00:00:00Z")
    assert validate_assets._canonical_json(first) == validate_assets._canonical_json(second)
    schema = json.loads((ROOT / "schemas" / "manifest-v1.schema.json").read_text())
    validate_assets.validate_manifest(first, schema)
    first["assets"]["time"]["sha256"] = "0" * 64
    with pytest.raises(validate_assets.ContractError, match="checksum"):
        validate_assets.validate_manifest_files(first, contract(), tmp_path)


def test_duplicate_message_identity_is_rejected(tmp_path):
    path = tmp_path / "fixture.grib2"
    write_grib(path)
    write_grib(path)
    spec = contract()["assets"]["time"]
    spec["expected_message_count"] = 2
    spec["messages"] *= 2
    with pytest.raises(validate_assets.ContractError, match="duplicate message identity"):
        validate_assets.validate_asset("time", spec, scan_grib.scan_grib(path), contract())


def test_invalid_layer_bounds_are_rejected(tmp_path):
    path = tmp_path / "fixture.grib2"
    write_grib(path, top=1, bottom=1)
    spec = contract()["assets"]["time"]
    spec["layer_semantics"] = {"bounds_units": "m"}
    with pytest.raises(validate_assets.ContractError, match="invalid layer bounds"):
        validate_assets.validate_asset("time", spec, scan_grib.scan_grib(path), contract())


def test_control_and_perturbed_member_semantics_are_validated(tmp_path):
    value = contract()
    spec = value["assets"]["time"]
    spec["expected_message_count"] = 4
    spec.pop("messages")
    spec["member_semantics"] = {
        "control_data_type": "fc",
        "control_message_count": 2,
        "perturbed_data_type": "pf",
        "required_member_values": [1],
        "cross_check_key": "perturbationNumber",
    }
    def header(data_type, number, forecast_time):
        return {
            "dataDate": 20260907,
            "dataTime": 1200,
            "gridType": "regular_ll",
            "dataType": data_type,
            "number": number,
            "perturbationNumber": number,
            "forecastTime": forecast_time,
        }

    scan = {
        "message_count": 4,
        "size_bytes": 1,
        "messages": [
            {"header": header("fc", None, 0)},
            {"header": header("pf", 1, 0)},
            {"header": header("fc", None, 24)},
            {"header": header("pf", 1, 24)},
        ],
    }
    validate_assets.validate_asset("time", spec, scan, value)


def test_unknown_manifest_schema_version_is_rejected(tmp_path):
    path = tmp_path / "fixture.grib2"
    write_grib(path)
    manifest = validate_assets.build_manifest(contract(), tmp_path, "test", "commit", "2026-09-08T00:00:00Z")
    manifest["schema_version"] = 2
    schema = json.loads((ROOT / "schemas" / "manifest-v1.schema.json").read_text())
    with pytest.raises(validate_assets.ContractError, match="schema_version"):
        validate_assets.validate_manifest(manifest, schema)

import importlib.util
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]


def load_generator():
    scripts = ROOT / "scripts"
    sys.path.insert(0, str(scripts))
    spec = importlib.util.spec_from_file_location("generate_ifs", scripts / "generate_ifs.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["generate_ifs"] = module
    spec.loader.exec_module(module)
    return module


generate_ifs = load_generator()


def test_declared_variants_and_runtime_contract():
    assert set(generate_ifs.ASSET_SPECS) == {"core", "time", "ensemble", "layers", "global"}
    contract = generate_ifs._contract(["time", "ensemble"])
    assert contract["assets"]["time"]["expected_message_count"] == 7
    ensemble = contract["assets"]["ensemble"]
    assert ensemble["expected_message_count"] == 42
    assert ensemble["member_semantics"]["required_member_values"] == list(range(1, 21))
    assert ensemble["requests"][1]["run"] == {"stream": "enfo", "type": "pf"}


def test_reused_input_rejects_wrong_run(tmp_path):
    wrong = tmp_path / "wrong.grib2"
    wrong.write_bytes(b"not a grib")
    with pytest.raises(ValueError, match="no GRIB messages"):
        generate_ifs._check_reuse(wrong, generate_ifs.ASSET_SPECS["global"], generate_ifs.ASSET_SPECS["global"]["requests"][0])


def test_failure_leaves_no_target_file(tmp_path, monkeypatch):
    def fail(*_args, **_kwargs):
        raise RuntimeError("download failed")

    monkeypatch.setattr(generate_ifs, "_retrieve", fail)
    with pytest.raises(RuntimeError, match="download failed"):
        generate_ifs.generate(["global"], tmp_path)
    assert not (tmp_path / generate_ifs.ASSET_SPECS["global"]["file"]).exists()

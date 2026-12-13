"""Interchange tests for Paoloni CSV and panel-local CAM geometry."""
import csv
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import pytest

SCRIPT = Path(__file__).parents[1] / "skills/cad-fabrication/scripts/export_panels.py"
spec = importlib.util.spec_from_file_location("fabrication_export", SCRIPT)
export = importlib.util.module_from_spec(spec)
spec.loader.exec_module(export)


@pytest.fixture()
def job():
    return {"schema": export.SCHEMA, "units": "mm", "panels": [{
        "id": "P-001", "name": 'Tür, außen; "links"', "material": "Musterholz",
        "u_mm": 380.25, "v_mm": 730.5, "thickness_mm": 19, "quantity": 2, "grain_axis": "u",
        "machining_face": "inside; U from front, V from bottom",
        "frame": {"origin_mm": [19, -1.5, 120], "u": [0, 1, 0], "v": [0, 0, 1], "depth": [-1, 0, 0]},
        "operations": [
            {"type": "drill", "label": "B", "u_mm": 35, "v_mm": 64, "diameter_mm": 5, "depth_mm": 12},
            {"type": "drill", "label": "H", "u_mm": 110, "v_mm": 90, "diameter_mm": 4, "depth_mm": 19},
            {"type": "rectangular_groove", "label": "G", "u_mm": 360.25, "v_mm": 0,
             "size_u_mm": 8.2, "size_v_mm": 730.5, "depth_mm": 6},
        ],
    }]}


def test_paoloni_dimensions_and_grain_are_separate_from_cam_axes(tmp_path, job):
    csv_path, cam_path = export.write_exports(job, tmp_path)
    assert csv_path.read_bytes().startswith(b"\xef\xbb\xbf")
    with csv_path.open(encoding="utf-8-sig", newline="") as stream:
        row, = csv.DictReader(stream, delimiter=";")
    assert row == {"Name-Beschreibung": 'P-001 · Tür, außen; "links" · Musterholz',
                   "Länge": "730,5", "Breite": "380,25", "Dicke": "19", "Anzahl": "2", "Faser": "quer"}
    cam = json.loads(cam_path.read_text())
    part, = cam["panels"]
    assert cam["machine_program"] is cam["production_release"] is False
    assert (part["u_mm"], part["v_mm"], part["frame"]["depth"]) == (380.25, 730.5, [-1, 0, 0])
    assert [op["through"] for op in part["operations"]] == [False, True, False]
    assert part["operations"][2]["size_u_mm"] == 8.2


@pytest.mark.parametrize(("field", "value", "message"), [
    ("depth_mm", 20, "depth exceeds"),
    ("u_mm", 1, "breaks a panel edge"),
    ("diameter_mm", 5.005, "two decimal places"),
])
def test_invalid_holes_fail_without_creating_exports(tmp_path, job, field, value, message):
    job["panels"][0]["operations"][0][field] = value
    with pytest.raises(ValueError, match=message):
        export.write_exports(job, tmp_path)
    assert not list(tmp_path.iterdir())


def test_cli_creates_both_outputs_and_preserves_a_previous_run(tmp_path, job):
    model = tmp_path / "input.json"
    model.write_text(json.dumps(job))
    out = tmp_path / "result"
    command = [sys.executable, str(SCRIPT), str(model), str(out)]
    subprocess.run(command, check=True, capture_output=True)
    before = {path.name: path.read_bytes() for path in out.iterdir()}
    result = subprocess.run(command, capture_output=True, text=True)
    assert result.returncode == 2 and "output directory exists" in result.stderr
    assert {path.name: path.read_bytes() for path in out.iterdir()} == before


def test_mirrored_frame_is_rejected(tmp_path, job):
    """u × v must point out of the machined face; swapping u and v mirrors the panel."""
    frame = job["panels"][0]["frame"]
    frame["u"], frame["v"] = frame["v"], frame["u"]
    with pytest.raises(ValueError, match="mirrored axes"):
        export.write_exports(job, tmp_path)
    assert not list(tmp_path.iterdir())

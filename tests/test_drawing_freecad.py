"""FreeCAD drawings: views, dimensions, hole callouts, QA gate, PDF."""
import json
import os

import pytest

from conftest import load_plugin

P = load_plugin()
from hermes_shaperotator.core.state import STATE  # noqa: E402
from hermes_shaperotator.core.tools import HANDLERS  # noqa: E402

HAS_FC = STATE.backend("freecad").available()[0]
pytestmark = pytest.mark.skipif(not HAS_FC, reason="FreeCAD not installed")


def call(_tool, **a):
    return json.loads(HANDLERS[_tool](a))


@pytest.fixture()
def plate(tmp_path, monkeypatch):
    monkeypatch.setitem(STATE.settings, "job_dir", str(tmp_path / "jobs"))
    monkeypatch.setitem(STATE.settings, "standard", "AS1100")
    monkeypatch.setenv("HERMES_SHAPEROTATOR_DATA", str(tmp_path))
    STATE.job_dir = None
    STATE.backend_name = "freecad"
    commands = [
        ("cad_document", {"action": "new_part", "name": "Bracket plate"}),
        ("cad_sketch", {"plane": "XY", "shapes": [
            {"shape": "rect", "x": 60, "y": 25, "width": 120, "height": 50}]}),
        ("cad_feature", {"type": "extrude", "distance": 10}),
        ("cad_sketch", {"plane": "XY", "offset": 10, "shapes": [
            {"shape": "circle", "x": x, "y": 25, "diameter": 11} for x in (20, 100)]}),
        ("cad_feature", {"type": "extrude", "distance": 10, "operation": "cut"}),
    ]
    for tool, args in commands:
        result = call(tool, **args)
        assert result["ok"], result
    return tmp_path


def test_sheet_check_gate_and_pdf(plate):
    r = call("cad_drawing", action="new", standard="AS1100", sheet_size="A3")
    assert r["ok"], r
    r = call("cad_drawing", action="part_sheet", views="front,top,right,iso")
    assert r["ok"], r
    assert r["views"] == ["front", "top", "right", "iso"] and r["projection"] == "third angle"
    assert "2× Ø11 THRU" in r["hole_callouts"]
    dims = " | ".join(r["dimensions"])
    assert "overall length: 120.0" in dims and "overall width: 50.0" in dims and "overall height: 10.0" in dims
    chk = call("cad_drawing", action="check")
    assert chk["issues"] > 0 and not chk["export_allowed"]          # title block still empty
    blocked = P._pre_tool_call(tool_name="cad_drawing", args={"action": "export_pdf"})
    assert blocked and blocked["action"] == "block"
    call("cad_drawing", action="properties", properties={"title": "Bracket plate", "drawing_number": "HC-001",
                                                           "material": "AS/NZS 3678-250 10 mm", "drawn_by": "Hermes"})
    chk = call("cad_drawing", action="check")
    assert chk["issues"] == 0, chk["report"]
    assert P._pre_tool_call(tool_name="cad_drawing", args={"action": "export_pdf"}) is None
    png = call("cad_drawing", action="render", path=str(plate / "sheet.png"))
    assert png["ok"] and os.path.getsize(png["path"]) > 20_000
    pdf = call("cad_drawing", action="export_pdf", path=str(plate / "sheet.pdf"))
    assert pdf["ok"] and open(pdf["path"], "rb").read(4) == b"%PDF"


def test_first_angle_layout(plate):
    call("cad_drawing", action="new", standard="ISO")
    r = call("cad_drawing", action="part_sheet", views="front,top,right")
    assert r["ok"] and r["projection"] == "first angle"


def test_rendered_sheet_reaches_the_pane(plate, monkeypatch):
    import asyncio
    import importlib.util
    monkeypatch.setenv("HERMES_SHAPEROTATOR_DATA", str(plate))
    call("cad_drawing", action="new")
    call("cad_drawing", action="part_sheet")
    call("cad_drawing", action="render", path=str(plate / "pane.png"))
    spec = importlib.util.spec_from_file_location(
        "hcad_api2", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "dashboard",
                                  "plugin_api.py"))
    api = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(api)
    d = asyncio.run(api.drawing())
    assert d["data_url"].startswith("data:image/png;base64,") and len(d["data_url"]) > 20_000


def test_handler_enforces_gate_and_force_once(plate):
    call("cad_drawing", action="new")
    call("cad_drawing", action="part_sheet")
    r = call("cad_drawing", action="export_pdf", path=str(plate / "x.pdf"))
    assert not r["ok"] and "QA gate" in r["error"]                    # no check yet
    assert "QA gate" in P._slash("force-export")
    assert P._pre_tool_call(tool_name="cad_drawing", args={"action": "export_pdf"}) is None
    assert call("cad_drawing", action="export_pdf", path=str(plate / "x.pdf"))["ok"]
    r = call("cad_drawing", action="export_pdf", path=str(plate / "y.pdf"))
    assert not r["ok"]                                                  # override was one-shot


def test_long_panel_exports_with_clear_views_and_hole_label(plate):
    step = plate / "long_panel.step"
    worker = STATE.backend("freecad")
    built = worker.call("python", code=f"""
panel = Part.makeBox(600, 2400, 19)
panel = panel.cut(Part.makeBox(8, 2402, 9, V(572, -1, 10)))
for y in range(64, 193, 32):
    panel = panel.cut(Part.makeCylinder(2.5, 12, V(37, y, 7)))
panel.exportStep({str(step)!r})
""")
    assert not built.get("error"), built
    props = {"title": "Long panel", "drawing_number": "P-001", "material": "Panel 19 mm", "drawn_by": "Test"}
    assert call("cad_drawing", action="new", standard="DIN", sheet_size="A3", properties=props)["ok"]
    layout = call("cad_drawing", action="part_sheet", standard="DIN", model_path=str(step),
                  views="top,front,right,iso")
    assert layout["ok"] and layout["scale"] == "1:20", layout
    assert layout["hole_callouts"] == ["5× Ø5 × 12 DEEP"]

    checked = call("cad_drawing", action="check")
    assert checked["export_allowed"], checked["report"]
    result = worker.call("python", code="""
import __main__
sheet = __main__._DRAWING['sheet']
note, = sheet.notes
x, _ = note['label']
left, _, right, _ = sheet._view_box(note['view'])
assert (x < left if note['align'] == 'right' else x > right)
assert sheet.extent('front')[1] > sheet.extent('top')[3]
assert sheet.views['front']['origin'][1] == sheet.views['right']['origin'][1]
""")
    assert not result.get("error"), result
    pdf = plate / "long_panel.pdf"
    exported = call("cad_drawing", action="export_pdf", path=str(pdf))
    assert exported["ok"] and pdf.read_bytes().startswith(b"%PDF"), exported


@pytest.mark.parametrize("sheet_size", ["A3", "A2"])
def test_large_assembly_fits_at_an_automatic_scale_but_respects_manual_scale(plate, sheet_size):
    model = plate / "wide_assembly.step"
    built = STATE.backend("freecad").call("python", code=f"""
members = [Part.makeBox(19, 600, 880, V(x, 0, 0)) for x in (0, 990, 1980, 2981)]
members.append(Part.makeBox(3000, 620, 20, V(0, -20, 880)))
Part.Compound(members).exportStep({str(model)!r})
""")
    assert not built.get("error"), built
    props = {"title": "Wide assembly", "drawing_number": "A-001", "material": "Panel", "drawn_by": "Test"}
    assert call("cad_drawing", action="new", standard="AS1100", sheet_size=sheet_size, properties=props)["ok"]
    args = {"action": "part_sheet", "model_path": str(model), "views": "front,top,right,iso"}
    automatic = call("cad_drawing", **args)
    assert automatic["ok"] and automatic["projection"] == "third angle", automatic
    # A2 initially fits at 1:10 by model size, but needs 1:20 once the views are laid out.
    assert automatic["scale"] == "1:20", automatic
    checked = call("cad_drawing", action="check")
    assert checked["export_allowed"], checked["report"]
    manual = call("cad_drawing", **args, scale=0.1)
    assert manual["ok"] and manual["scale"] == "1:10", manual
    assert not call("cad_drawing", action="check")["export_allowed"]

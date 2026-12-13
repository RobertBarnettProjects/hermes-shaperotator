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
def plate(tmp_path):
    STATE.settings["job_dir"] = str(tmp_path / "jobs")
    STATE.job_dir = None
    STATE.backend_name = "freecad"
    call("cad_document", action="new_part", name="Bracket plate")
    call("cad_sketch", plane="XY", shapes=[{"shape": "rect", "x": 60, "y": 25, "width": 120, "height": 50}])
    call("cad_feature", type="extrude", distance=10)
    call("cad_feature", type="hole", x=20, y=25, diameter=11)
    call("cad_feature", type="hole", x=100, y=25, diameter=11)
    return tmp_path


def test_sheet_check_gate_and_pdf(plate):
    r = call("cad_drawing", action="new", standard="AS1100", sheet_size="A3")
    assert r["ok"], r
    r = call("cad_drawing", action="part_sheet", views="front,top,right,iso", standard="AS1100")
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
    r = call("cad_drawing", action="part_sheet", views="front,top,right", standard="ISO")
    assert r["ok"] and r["projection"] == "first angle"


def test_rendered_sheet_reaches_the_pane(plate, monkeypatch):
    import asyncio
    import importlib.util
    monkeypatch.setenv("HERMES_SHAPEROTATOR_DATA", str(plate))
    call("cad_drawing", action="new", standard="ISO")
    call("cad_drawing", action="part_sheet", standard="ISO")
    call("cad_drawing", action="render", path=str(plate / "pane.png"))
    spec = importlib.util.spec_from_file_location(
        "hcad_api2", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "dashboard",
                                  "plugin_api.py"))
    api = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(api)
    d = asyncio.run(api.drawing())
    assert d["data_url"].startswith("data:image/png;base64,") and len(d["data_url"]) > 20_000


def test_handler_enforces_gate_and_force_once(plate):
    call("cad_drawing", action="new", standard="ISO")
    call("cad_drawing", action="part_sheet", standard="ISO")
    r = call("cad_drawing", action="export_pdf", path=str(plate / "x.pdf"))
    assert not r["ok"] and "QA gate" in r["error"]                    # no check yet
    assert "QA gate" in P._slash("force-export")
    assert P._pre_tool_call(tool_name="cad_drawing", args={"action": "export_pdf"}) is None
    assert call("cad_drawing", action="export_pdf", path=str(plate / "x.pdf"))["ok"]
    r = call("cad_drawing", action="export_pdf", path=str(plate / "y.pdf"))
    assert not r["ok"]                                                  # override was one-shot


def test_concave_fillet_is_not_a_hole(tmp_path):
    """A fillet is a concave cylinder too, so the bore detector used to call it a hole: an L-block
    with one R4 fillet came out with a 'Ø8 THRU' callout, a centre mark and invented position
    dimensions. Only a real bore (>= 180 deg of arc) may be called out."""
    STATE.settings["job_dir"] = str(tmp_path / "jobs")
    STATE.job_dir = None
    STATE.backend_name = "freecad"
    call("cad_document", action="new_part", name="Filleted corner")
    # L in the XZ plane, extruded: material fills everything but the (x < 10, z > 10) quadrant,
    # so the corner at (10, 10) is a concave (re-entrant) edge.
    call("cad_sketch", plane="XZ",
         shapes=[{"shape": "profile", "points": [[0, 0], [60, 0], [60, 10], [10, 10], [10, 40], [0, 40]]}])
    call("cad_feature", type="extrude", distance=20, direction="symmetric")
    edge = call("cad_inspect", what="find_edge", x=10, y=0, z=10)["edge"]
    call("cad_feature", type="fillet", radius=4, edges=[edge])

    call("cad_drawing", action="new", standard="ISO")
    r = call("cad_drawing", action="part_sheet", views="front,top,right", standard="ISO")
    assert r["ok"], r
    assert r["hole_callouts"] == [], r["hole_callouts"]
    assert not any("Ø" in d for d in r["dimensions"]), r["dimensions"]



def test_bore_split_by_two_keyways_is_still_a_hole(tmp_path):
    """Two opposite keyways split a Ø20 bore into two faces of about 145 deg each. They are one hole:
    the faces of a bore are judged by their total arc, not one by one."""
    STATE.settings["job_dir"] = str(tmp_path / "jobs")
    STATE.job_dir = None
    STATE.backend_name = "freecad"
    call("cad_document", action="new_part", name="Hub")
    call("cad_sketch", plane="XY", shapes=[{"shape": "rect", "x": 30, "y": 30, "width": 60, "height": 60}])
    call("cad_feature", type="extrude", distance=20)
    call("cad_feature", type="hole", x=30, y=30, diameter=20)
    call("cad_sketch", plane="XY", shapes=[{"shape": "rect", "x": 30, "y": 41, "width": 6, "height": 6},
                                           {"shape": "rect", "x": 30, "y": 19, "width": 6, "height": 6}])
    call("cad_feature", type="extrude", distance=20, operation="cut", extent="all")

    call("cad_drawing", action="new", standard="ISO")
    r = call("cad_drawing", action="part_sheet", views="front,top,right", standard="ISO")
    assert r["ok"], r
    assert r["hole_callouts"] == ["Ø20 THRU"], r["hole_callouts"]

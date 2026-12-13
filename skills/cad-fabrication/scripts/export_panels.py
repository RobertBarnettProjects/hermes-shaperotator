#!/usr/bin/env python3
"""Export a rectangular-panel schedule and a controller-neutral CAM handoff."""
import argparse
import csv
from decimal import Decimal
import json
import math
from pathlib import Path
import re
import tempfile

SCHEMA = "shaperotator.panel-fabrication.v1"
CUT_LIST = "Paoloni-Stueckliste.csv"
CAM_DATA = "CAM-Bearbeitungen.json"
HEADER = ("Name-Beschreibung", "Länge", "Breite", "Dicke", "Anzahl", "Faser")
AXES = {(1, 0, 0), (0, 1, 0), (0, 0, 1), (-1, 0, 0), (0, -1, 0), (0, 0, -1)}


def number(value, field, *, signed=False):
    if type(value) not in (int, float) or abs(value) > 999999.99 or not math.isfinite(value):
        raise ValueError(f"{field}: expected a finite length in mm")
    rounded = round(value, 2)
    if abs(value - rounded) > 1e-8 or (not signed and rounded < 0):
        raise ValueError(f"{field}: invalid length or more than two decimal places")
    return Decimal(str(rounded))


def positive(value, field):
    result = number(value, field)
    if result <= 0:
        raise ValueError(f"{field}: expected a positive length")
    return result


def text(value, field):
    if not isinstance(value, str) or not value.strip() or any(ord(char) < 32 for char in value):
        raise ValueError(f"{field}: expected single-line text")
    return value.strip()


def panel_frame(frame):
    if not isinstance(frame, dict):
        raise ValueError("frame: expected an object")
    origin = frame.get("origin_mm")
    basis = [frame.get(axis) for axis in ("u", "v", "depth")]
    if not isinstance(origin, list) or len(origin) != 3:
        raise ValueError("frame.origin_mm: expected three assembly coordinates")
    if any(not isinstance(axis, list) or len(axis) != 3 or
           any(type(n) is not int for n in axis) or tuple(axis) not in AXES for axis in basis):
        raise ValueError("frame: expected signed unit axes along assembly X/Y/Z")
    if len({tuple(abs(n) for n in axis) for axis in basis}) != 3:
        raise ValueError("frame: axes must be perpendicular")
    (a1, a2, a3), (b1, b2, b3) = basis[0], basis[1]
    if [a2 * b3 - a3 * b2, a3 * b1 - a1 * b3, a1 * b2 - a2 * b1] != [-n for n in basis[2]]:
        raise ValueError("frame: mirrored axes; u × v must point out of the machined face (opposite to depth)")
    return {"origin_mm": [float(number(n, "frame.origin_mm", signed=True)) for n in origin],
            "u": basis[0], "v": basis[1], "depth": basis[2]}


def operations(features, u_max, v_max, thickness):
    if not isinstance(features, list):
        raise ValueError("operations: expected a list (empty for an unmachined panel)")
    result = []
    for op in features:
        if not isinstance(op, dict):
            raise ValueError("operation: expected an object")
        label = text(op.get("label"), "operation.label")
        u, v = (number(op.get(axis + "_mm"), f"{label}.{axis}") for axis in ("u", "v"))
        depth = positive(op.get("depth_mm"), f"{label}.depth")
        kind = op.get("type")
        record = {"type": kind, "label": label, "u_mm": float(u), "v_mm": float(v),
                  "depth_mm": float(depth), "through": depth == thickness}
        if depth > thickness:
            raise ValueError(f"{label}: depth exceeds panel thickness")
        if kind == "drill":
            diameter = positive(op.get("diameter_mm"), f"{label}.diameter")
            radius = diameter / 2
            if u-radius < 0 or u+radius > u_max or v-radius < 0 or v+radius > v_max:
                raise ValueError(f"{label}: hole breaks a panel edge")
            record["diameter_mm"] = float(diameter)
        elif kind == "rectangular_groove":
            du, dv = (positive(op.get(f"size_{axis}_mm"), f"{label}.size_{axis}") for axis in ("u", "v"))
            if u+du > u_max or v+dv > v_max:
                raise ValueError(f"{label}: groove exceeds panel outline")
            record.update(size_u_mm=float(du), size_v_mm=float(dv))
        else:
            raise ValueError(f"{label}: unknown operation type")
        result.append(record)
    return result


def prepare(document):
    if not isinstance(document, dict) or document.get("schema") != SCHEMA or document.get("units") != "mm":
        raise ValueError(f"expected schema {SCHEMA} and units mm")
    parts = document.get("panels")
    if not isinstance(parts, list) or not 1 <= len(parts) <= 1000:
        raise ValueError("expected 1 to 1000 panels")
    rows, panels, used = [], [], set()
    for part in parts:
        if not isinstance(part, dict):
            raise ValueError("panel: expected an object")
        code = part.get("id")
        if not isinstance(code, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,31}", code):
            raise ValueError("panel.id: expected a part ID of 1 to 32 ASCII characters")
        if code.casefold() in used:
            raise ValueError(f"{code}: duplicate part ID")
        used.add(code.casefold())
        try:
            name = text(part.get("name"), "name")
            material = text(part.get("material"), "material")
            face = text(part.get("machining_face"), "machining_face")
            u, v, t = (positive(part.get(f"{axis}_mm"), axis) for axis in ("u", "v", "thickness"))
            qty = part.get("quantity")
            if type(qty) is not int or not 1 <= qty <= 9999:
                raise ValueError("quantity: expected a whole number between 1 and 9999")
            grain = part.get("grain_axis")
            if grain not in ("u", "v", "free"):
                raise ValueError("grain_axis: expected u, v or free")
            length_axis = "u" if u >= v else "v"
            direction = "frei" if grain == "free" else "längs" if grain == length_axis else "quer"
            label = f"{code} · {name} · {material}"
            if len(label) > 100:
                raise ValueError("part ID, name and material together exceed the 100-character import limit")
            feature_records = operations(part.get("operations"), u, v, t)
            frame = panel_frame(part.get("frame"))
        except ValueError as exc:
            raise ValueError(f"{code}: {exc}") from exc
        rows.append((label, decimal_comma(max(u, v)), decimal_comma(min(u, v)), decimal_comma(t), qty, direction))
        panels.append({"id": code, "name": name, "material": material, "machining_face": face,
                       "quantity": qty, "u_mm": float(u), "v_mm": float(v), "thickness_mm": float(t),
                       "grain_axis": grain, "frame": frame, "operations": feature_records})
    return rows, {"schema": SCHEMA, "units": "mm", "machine_program": False,
                  "production_release": False, "panels": panels}


def decimal_comma(value):
    return format(value, ".2f").rstrip("0").rstrip(".").replace(".", ",")


def write_exports(document, directory):
    rows, cam = prepare(document)
    outputs = [directory / name for name in (CUT_LIST, CAM_DATA)]
    if any(path.exists() or path.is_symlink() for path in outputs):
        raise FileExistsError("fabrication export files already exist")
    with outputs[0].open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream, delimiter=";")
        writer.writerow(HEADER)
        writer.writerows(rows)
    with outputs[1].open("x", encoding="utf-8") as stream:
        json.dump(cam, stream, indent=2, ensure_ascii=False, allow_nan=False)
        stream.write("\n")
    return outputs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help=f"UTF-8 input JSON using {SCHEMA}")
    parser.add_argument("output", type=Path, help="new output directory")
    args = parser.parse_args()
    try:
        if args.output.exists() or args.output.is_symlink():
            raise FileExistsError(f"output directory exists: {args.output}")
        document = json.loads(args.input.read_text(encoding="utf-8-sig"))
        with tempfile.TemporaryDirectory(prefix=".fabrication-", dir=args.output.parent) as temp:
            stage = Path(temp)
            write_exports(document, stage)
            stage.rename(args.output)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"{CUT_LIST}\n{CAM_DATA}")


if __name__ == "__main__":
    main()

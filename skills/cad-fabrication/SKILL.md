---
name: cad-fabrication
description: Export a Paoloni P3200 SX cut-list CSV and neutral CNC machining data from dimensioned rectangular CAD panels. Use for cabinet, furniture or sheet-goods handoffs that need a cut list, hole positions or groove geometry.
metadata:
  hermes:
    tags: [cad, cabinetry, cutting-list, cam]
---

# Panel fabrication handoff

For a panel job, derive the input from the same measured model or parameter file as the drawing. Keep each panel's ID, blank size, grain, machining face and local U/V zero. Use the job's actual construction data for holes and grooves. This exporter handles rectangular blanks and the operations in [the input format](references/format.md).

Run the bundled `scripts/export_panels.py INPUT_JSON NEW_OUTPUT_DIR` with Python 3. The CSV imports through **Stückliste → Stücklisten → Stückliste aus CSV importieren** in EF-Sinn's P3200 SX app. Deliver the CSV with the model revision. Verify part IDs, quantities, units and grain against the drawing.

The CAM JSON describes geometry in the panel's own coordinate system. For a machine program, obtain the router model, controller and firmware, confirmed postprocessor, stock setup, tool data and machining parameters. Run the machine-specific CAM and verify the resulting toolpaths with those inputs before releasing the program.

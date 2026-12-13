# Panel input format

Supply a UTF-8 JSON object with `schema: "shaperotator.panel-fabrication.v1"`, `units: "mm"` and a list named `panels`.

Each panel has these fields.

| Field | Meaning |
| --- | --- |
| `id`, `name`, `material` | Unique part ID, description and material |
| `u_mm`, `v_mm`, `thickness_mm`, `quantity` | Rectangular blank sizes and count |
| `grain_axis` | `u`, `v` or `free`, explicitly selected in the model |
| `machining_face` | Description of the machined face and datum |
| `frame` | `origin_mm` in assembly XYZ and three signed assembly unit vectors `u`, `v`, `depth`. Depth points into the panel, and u × v points out of the machined face (u × v = −depth); a mirrored frame is rejected. |
| `operations` | Array of features. Empty for an unmachined blank. |

An operation has `type`, `label`, `u_mm`, `v_mm` and `depth_mm`. A `drill` uses its centre and `diameter_mm`. A `rectangular_groove` uses its lower U/V corner and `size_u_mm`, `size_v_mm`. `depth_mm` is measured from the named face into the stock. For each panel, the exporter checks operation bounds and determines whether the operation goes through: an operation goes through when `depth_mm` equals the thickness, and one deeper than the panel is rejected.

The Paoloni CSV puts the longer stock dimension in Länge and the other in Breite. The exporter maps grain to längs, quer or frei relative to those dimensions. The CAM JSON preserves the native U/V coordinates and marks the result as geometry data awaiting CAM and manufacturing release. Distances are millimetres. Each physical panel can have its own ID even when several share stock dimensions.

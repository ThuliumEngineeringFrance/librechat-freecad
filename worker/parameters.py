"""Validate the worker's declarative geometry requests without importing FreeCAD."""

from dataclasses import dataclass
import json
import math
from pathlib import Path


FIELDS = {
    "box": ("length", "width", "height"),
    "cylinder": ("diameter", "height"),
    "plate_with_holes": ("length", "width", "thickness", "hole_diameter", "edge_offset_x", "edge_offset_y"),
}
UNIT_TO_MM = {"mm": 1, "cm": 10, "in": 25.4}
MIN_MM, MAX_MM = 0.1, 1000
MIN_CLEARANCE_MM = 0.1
MAX_REQUEST_BYTES = 4096


@dataclass(frozen=True)
class ModelRequest:
    shape: str
    dimensions_mm: tuple[float, ...]


def validate_request(payload):
    if not isinstance(payload, dict) or payload.keys() != {"shape", "units", "parameters"}:
        raise ValueError("Champs attendus : shape, units, parameters")
    shape, units, parameters = (payload[key] for key in ("shape", "units", "parameters"))
    if not isinstance(shape, str) or shape not in FIELDS:
        raise ValueError("Forme attendue : box, cylinder ou plate_with_holes")
    if not isinstance(units, str) or units not in UNIT_TO_MM:
        raise ValueError("Unités attendues : mm, cm ou in")
    fields = FIELDS[shape]
    if not isinstance(parameters, dict) or parameters.keys() != set(fields):
        raise ValueError(f"Paramètres attendus pour {shape} : {', '.join(fields)}")

    dimensions = []
    factor = UNIT_TO_MM[units]
    for field in fields:
        value = parameters[field]
        if type(value) not in (int, float) or not MIN_MM / factor <= value <= MAX_MM / factor:
            raise ValueError(f"{field} doit être un nombre fini entre {MIN_MM} et {MAX_MM} mm après conversion")
        dimensions.append(float(value * factor))

    if shape == "plate_with_holes":
        length, width, _, diameter, offset_x, offset_y = dimensions
        for span, offset in ((length, offset_x), (width, offset_y)):
            clearances = (offset - diameter / 2, span - 2 * offset - diameter)
            if any(gap < MIN_CLEARANCE_MM and not math.isclose(gap, MIN_CLEARANCE_MM, abs_tol=1e-9)
                   for gap in clearances):
                raise ValueError(f"Garder au moins {MIN_CLEARANCE_MM} mm entre les trous et avec les bords")
    return ModelRequest(shape, tuple(dimensions))


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Clé JSON en double")
        result[key] = value
    return result


def load_request(path: Path):
    with path.open("rb") as request_file:
        data = request_file.read(MAX_REQUEST_BYTES + 1)
    if len(data) > MAX_REQUEST_BYTES:
        raise ValueError(f"La demande dépasse {MAX_REQUEST_BYTES} octets")
    try:
        return validate_request(json.loads(data.decode("utf-8"), object_pairs_hook=unique_object))
    except RecursionError as exc:
        raise ValueError("JSON trop profondément imbriqué") from exc

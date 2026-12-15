import json
from pathlib import Path
import tempfile
import unittest

from worker.parameters import MAX_REQUEST_BYTES, load_request, validate_request
from worker.smoke_box import publish_exports


def request(shape, **parameters):
    return {"shape": shape, "units": "mm", "parameters": parameters}


class ModelParametersTest(unittest.TestCase):
    def test_shapes_and_conversion(self):
        box = request("box", length=2, width=1.5, height=1)
        box["units"] = "cm"
        self.assertEqual(validate_request(box).dimensions_mm, (20, 15, 10))
        cylinder = request("cylinder", diameter=1, height=2)
        cylinder["units"] = "in"
        self.assertEqual(validate_request(cylinder).dimensions_mm, (25.4, 50.8))
        plate = request("plate_with_holes", length=100, width=60, thickness=5,
                        hole_diameter=5, edge_offset_x=10, edge_offset_y=10)
        self.assertEqual(validate_request(plate).dimensions_mm, (100, 60, 5, 5, 10, 10))

    def test_invalid_dimensions(self):
        for value in (-1, 0, 0.01, 1001, 10**400, float("nan"), float("inf"), True, "10", None):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "diameter"):
                validate_request(request("cylinder", diameter=value, height=5))

    def test_rejects_holes_outside_tangent_or_overlapping(self):
        for offset in (2, 2.5, 11, 27.5, 30):
            with self.subTest(offset=offset), self.assertRaisesRegex(ValueError, "bords"):
                validate_request(request("plate_with_holes", length=60, width=25, thickness=5,
                                         hole_diameter=5, edge_offset_x=offset, edge_offset_y=10))

    def test_schema_requires_exact_fields(self):
        box = request("box", length=1, width=1, height=1)
        for payload in ([], box | {"output": "/tmp"}, box | {"shape": []}, box | {"units": "ft"},
                        box | {"parameters": {"height": 1}}, request("cylinder", diameter=1, height=2, radius=1)):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                validate_request(payload)

    def test_load_request_limits_json(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "request.json"
            path.write_text(json.dumps(request("cylinder", diameter=1, height=2)), encoding="utf-8")
            self.assertEqual(load_request(path).dimensions_mm, (1, 2))
            for text in ('{"shape":"box","shape":"cylinder"}', '[' * 1500 + ']' * 1500,
                         ' ' * (MAX_REQUEST_BYTES + 1)):
                path.write_text(text, encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_request(path)

    def test_never_exposes_partial_exports_on_build_failure(self):
        def fail(folder):
            (folder / "incomplete.stl").touch()
            raise RuntimeError("worker failed")

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "model"
            with self.assertRaisesRegex(RuntimeError, "worker failed"):
                publish_exports(output, fail)
            self.assertEqual(list(Path(directory).iterdir()), [])
            output.mkdir()
            with self.assertRaises(FileExistsError):
                publish_exports(output, fail)

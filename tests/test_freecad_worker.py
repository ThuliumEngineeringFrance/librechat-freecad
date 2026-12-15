from importlib.util import find_spec
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from worker.smoke_box import check_solid


@unittest.skipUnless(find_spec("FreeCAD"), "Nécessite un Python avec FreeCAD")
class FreeCADWorkerTest(unittest.TestCase):
    def test_legacy_demo_cli(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "demo"
            run = subprocess.run([sys.executable, "-m", "worker", str(output)], capture_output=True, timeout=60)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertEqual({file.name for file in output.iterdir()},
                             {"demo-box.FCStd", "demo-box.step", "demo-box.stl"})

    def test_exports_and_editable_plate(self):
        import FreeCAD as app

        models = {
            "box": {"length": 2, "width": 1.5, "height": 1},
            "cylinder": {"diameter": 2.5, "height": 4},
            "plate_with_holes": {"length": 10, "width": 6, "thickness": 0.5, "hole_diameter": 0.5,
                                 "edge_offset_x": 1, "edge_offset_y": 1.5},
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for shape, parameters in models.items():
                with self.subTest(shape=shape):
                    request = root / "request.json"
                    request.write_text(json.dumps({"shape": shape, "units": "cm", "parameters": parameters}),
                                       encoding="utf-8")
                    output = root / shape
                    run = subprocess.run([sys.executable, "-m", "worker", str(output), "--request", str(request)],
                                         capture_output=True, timeout=60)
                    self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
                    self.assertEqual({file.name for file in output.iterdir()},
                                     {"model.FCStd", "model.step", "model.stl"})
                    if shape == "plate_with_holes":
                        doc = app.openDocument(str(output / "model.FCStd"))
                        try:
                            self.assert_holes(app, doc.Plate.Shape, 100, 5)
                            doc.Blank.Length = 110
                            doc.Blank.HoleDiameter = 8
                            doc.recompute()
                            check_solid(doc.Plate.Shape, (110, 60, 5), (110 * 60 - 4 * math.pi * 4**2) * 5)
                            self.assert_holes(app, doc.Plate.Shape, 110, 8)
                        finally:
                            app.closeDocument(doc.Name)

    def assert_holes(self, app, shape, length, diameter):
        for x in (10, length - 10):
            for y in (15, 45):
                for z in (0.1, 2.5, 4.9):
                    self.assertFalse(shape.isInside(app.Vector(x, y, z), 1e-6, False))
                    self.assertFalse(shape.isInside(app.Vector(x + diameter / 2 - 0.05, y, z), 1e-6, False))
                    self.assertTrue(shape.isInside(app.Vector(x + diameter / 2 + 0.05, y, z), 1e-6, False))

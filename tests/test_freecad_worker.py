from importlib.util import find_spec
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from unittest.mock import MagicMock, patch

from worker.cad_script import generate, parse
from worker.errors import BuildError
from worker.smoke_box import check_solid, main


class DiagnosticTest(unittest.TestCase):
    def setUp(self):
        self.app, self.part, self.mesh, self.mesh_part = (MagicMock() for _ in range(4))
        modules = patch.dict(sys.modules, FreeCAD=self.app, Part=self.part, Mesh=self.mesh, MeshPart=self.mesh_part)
        modules.start()
        self.addCleanup(modules.stop)
        self.shape = self.part.makeBox.return_value
        self.shape.isNull.return_value = False
        self.shape.isValid.return_value = True
        self.shape.Solids = [self.shape]
        self.shape.Volume = 1
        for axis in 'XYZ':
            setattr(self.shape.BoundBox, axis + 'Min', 0)
            setattr(self.shape.BoundBox, axis + 'Max', 1)
            setattr(self.shape.BoundBox, axis + 'Length', 1)
        self.app.openDocument.return_value.getObject.return_value.Shape = self.shape
        self.part.Shape.return_value = self.shape
        self.steps = parse('# header\n\nresult = box(1,1,1)')

    def assert_failure(self, code, operation=False):
        with self.assertRaises(BuildError) as caught:
            generate(Path('.'), self.steps)
        expected = BuildError(code, 3, 'box') if operation else BuildError(code)
        self.assertEqual(caught.exception.details, expected.details)

    def test_geometry(self):
        for code, target, attr, value in (
            ('NULL_SHAPE', self.shape, 'isNull', lambda: True),
            ('INVALID_SHAPE', self.shape, 'isValid', lambda: False),
            ('NO_SOLID', self.shape, 'Solids', []),
            ('MULTIPLE_SOLIDS', self.shape, 'Solids', [1, 2]),
            ('VOLUME', self.shape, 'Volume', math.nan),
            ('BOUNDS', self.shape.BoundBox, 'XMax', 1001),
        ):
            with self.subTest(code=code), patch.object(target, attr, value):
                self.assert_failure(code, operation=True)

    def test_stages(self):
        doc = self.app.newDocument.return_value
        for code, method in (
            ('INIT', self.app.newDocument), ('OPERATION', self.part.makeBox),
            ('RECOMPUTE', doc.recompute), ('FCSTD', doc.saveAs), ('STEP', self.shape.exportStep),
            ('STL', self.mesh_part.meshFromShape.return_value.write), ('CHECK_FCSTD', self.app.openDocument),
            ('CHECK_STEP', self.shape.read), ('CHECK_STL', self.mesh.Mesh),
        ):
            with self.subTest(code=code):
                method.side_effect = RuntimeError('private')
                try:
                    self.assert_failure(code, operation=code == 'OPERATION')
                finally:
                    method.side_effect = None
        self.mesh.Mesh.return_value.isSolid.return_value = False
        self.assert_failure('OPEN_MESH')

    def test_cli_writes_only_safe_details_and_discards_staging(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script, output, diagnostic = root / 'source', root / 'model', root / 'error.json'
            script.write_text('result = box(1,1,1)', encoding='utf-8')
            self.part.makeBox.side_effect = RuntimeError('private')
            argv = ['worker', str(output), '--script', str(script), '--diagnostic', str(diagnostic)]
            with patch.object(sys, 'argv', argv), patch('sys.stderr'), self.assertRaises(SystemExit) as caught:
                main()
            self.assertEqual(caught.exception.code, 2)
            self.assertEqual(json.loads(diagnostic.read_text(encoding='utf-8')), BuildError('OPERATION', 1, 'box').details)
            self.assertEqual(set(root.iterdir()), {script, diagnostic})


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

    def test_chat_drawing_dimensions_and_live_update(self):
        from base64 import b64decode
        from types import SimpleNamespace
        from worker.drawing import TEMPLATES
        from worker.socket_service import dispatch, run_worker, share_viewer
        from worker.preview_renderer import PNG

        if not (find_spec('TechDraw') and find_spec('cairosvg') and
                (TEMPLATES / 'A4_Landscape_ISO7200TD.svg').exists()):
            self.skipTest('Nécessite TechDraw, le cartouche et CairoSVG')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            worker = SimpleNamespace(store=root, share_dir=None, build=run_worker)
            dims = dict(length=100, width=60, thickness=10, hole_diameter=8, edge_offset_x=10, edge_offset_y=10)
            request = dict(shape='plate_with_holes', units='mm', parameters=dims)
            model = dispatch(json.dumps(request).encode(), worker)['model_id']
            original = (root / model / 'model.FCStd').read_bytes()

            def preview(add=(), remove=(), reset=False):
                payload = dict(operation='preview_drawing', model_id=model, size='A4',
                               add=add, remove=remove, reset=reset)
                return dispatch(json.dumps(payload).encode(), worker)

            first = preview(add=['spacing_x', 'spacing_y'])
            self.assertEqual(first['status'], 'ready', first.get('message'))
            self.assertTrue(b64decode(first['png_base64']).startswith(PNG))
            self.assertFalse((root / model / '.viewer').exists())
            self.assertEqual(preview(add=['radius'])['status'], 'invalid')
            worker.share_dir = root / 'librechat-freecad-shares'
            worker.share_dir.mkdir()
            live = (root / share_viewer(worker, model)['viewer_url']).parent
            second = preview(add=['offset_x', 'offset_y'], remove=['width'])
            self.assertTrue(second['viewer_updated'])
            self.assertNotIn('width', second['dimensions'])
            self.assertIn('spacing_x', second['dimensions'])
            self.assertEqual((root / model / 'model.FCStd').read_bytes(), original)
            self.assertIn('>80</text>', (live / 'plan-2-A4.svg').read_text(encoding='utf-8'))
            request['parent_model_id'] = model
            dims['length'] = 120
            model = dispatch(json.dumps(request).encode(), worker)['model_id']
            self.assertIn('>100</text>', (live / 'plan-3-A4.svg').read_text(encoding='utf-8'))
            self.assertEqual(preview()['dimensions'], second['dimensions'])
            self.assertEqual(preview(reset=True)['dimensions'], ['height', 'hole_diameter', 'length', 'width'])

    def test_headless_live_drawings(self):
        from types import SimpleNamespace
        from worker.drawing import TEMPLATES
        from worker.socket_service import dispatch, run_worker, share_viewer

        if not find_spec('TechDraw') or not (TEMPLATES / 'A4_Landscape_ISO7200TD.svg').exists():
            self.skipTest('Nécessite TechDraw avec le cartouche ISO7200TD')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            worker = SimpleNamespace(store=root, share_dir=root / 'librechat-freecad-shares', build=run_worker)
            worker.share_dir.mkdir()
            for kind, dims, text in [
                ('box', dict(length=120, width=80, height=20), 'Bloc'),
                ('cylinder', dict(diameter=30, height=15), 'Ø30'),
                ('plate_with_holes', dict(length=100, width=60, thickness=10, hole_diameter=8,
                                           edge_offset_x=10, edge_offset_y=10), '4 × Ø8'),
            ]:
                request = dict(shape=kind, units='mm', parameters=dims)
                result = dispatch(json.dumps(request).encode(), worker)
                session = share_viewer(worker, result['model_id'])
                live = (root / session['viewer_url']).parent
                for revision in (1, 2):
                    if revision == 2:
                        request['parent_model_id'] = result['model_id']
                        dims['thickness' if kind == 'plate_with_holes' else 'height'] = 17
                        child = dispatch(json.dumps(request).encode(), worker)
                        self.assertEqual(child['viewer_url'], session['viewer_url'])
                        self.assertFalse((live / 'plan-1-A4.svg').exists())
                    manifest = json.loads((live / 'manifest.json').read_text())
                    self.assertEqual(manifest['revision'], revision)
                    for size in ('A4', 'A3'):
                        if not (TEMPLATES / f'{size}_Landscape_ISO7200TD.svg').exists():
                            continue
                        self.assertIn(size + '.svg', manifest['drawings'])
                        svg = (live / f'plan-{revision}-{size}.svg').read_text(encoding='utf-8')
                        for value in (text, 'Yann Challet', 'AVANT-PROJET'):
                            self.assertIn(value, svg)
                        if revision == 2:
                            self.assertIn('>17</text>', svg)
                        if find_spec('cairosvg'):
                            self.assertTrue((live / f'plan-{revision}-{size}.pdf').read_bytes().startswith(b'%PDF'))

    def assert_holes(self, app, shape, length, diameter):
        for x in (10, length - 10):
            for y in (15, 45):
                for z in (0.1, 2.5, 4.9):
                    self.assertFalse(shape.isInside(app.Vector(x, y, z), 1e-6, False))
                    self.assertFalse(shape.isInside(app.Vector(x + diameter / 2 - 0.05, y, z), 1e-6, False))
                    self.assertTrue(shape.isInside(app.Vector(x + diameter / 2 + 0.05, y, z), 1e-6, False))

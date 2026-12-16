from io import BytesIO
import json
import subprocess
import sys
from unittest.mock import patch
import os
from pathlib import Path
import socket
import socketserver
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
import unittest

from worker import sandbox_runner as runner, sandbox_service as service
from worker.errors import BuildError
from worker.sandbox_runner import HEADER, MAX_EXPORT_BYTES, NAMES
from worker.preview_renderer import PNG, VIEWS, render
from worker.sandbox_service import PREVIEW_PREFIX, build, render_preview, unpack_exports
from worker.socket_service import dispatch


FRAME = HEADER.pack(1, 2, 3) + b"abbccc"
SOURCE = "import Part\nresult = Part.makeBox(10, 20, 30)\n"


class ExportProtocolTest(unittest.TestCase):
    def test_accepts_only_complete_bounded_frames(self):
        self.assertEqual(list(unpack_exports(FRAME)), list(zip(NAMES, (b"a", b"bb", b"ccc"))))
        for frame in (b"", FRAME[:-1], FRAME + b"x", HEADER.pack(0, 1, 1) + b"xx",
                      HEADER.pack(MAX_EXPORT_BYTES, 1, 1)):
            with self.subTest(frame=frame), self.assertRaises(ValueError):
                list(unpack_exports(frame))

    def test_error_protocol(self):
        self.assertIsNone(service.check_error(FRAME))
        for code in runner.CODES:
            frame = runner.error_frame(code, 7)
            self.assertEqual(frame[:4], bytes(4))
            with self.assertRaises(BuildError) as caught:
                service.check_error(frame)
            self.assertEqual((caught.exception.code, caught.exception.line), (code, 7))
        for bad in (b'', frame[:-1], frame + b'secret', HEADER.pack(0, 0, 0),
                    HEADER.pack(0, len(runner.CODES) + 1, 0), HEADER.pack(0, 1, 2**32 - 1), FRAME[:-1]):
            with self.assertRaises(ValueError) as caught:
                service.check_error(bad)
            self.assertNotIsInstance(caught.exception, BuildError)

    def test_runner_reports_only_model_location_and_code(self):
        modules = dict(FreeCAD=SimpleNamespace(), MeshPart=SimpleNamespace(), Part=SimpleNamespace(Shape=int))
        for source, code, line in (("\nsecret =", "SYNTAX", 2), ("\nsecret", "NAME", 2),
                                   ("def f():\n    1/0\nf()", "DIVISION", 2),
                                   ("raise SystemExit('secret')", "PYTHON", 1),
                                   ("pass", "MISSING_RESULT", None), ("result=None", "RESULT_TYPE", None)):
            def execute(path, run_name):
                namespace = {}
                exec(compile(source, path, 'exec'), namespace)
                return namespace

            with self.subTest(code=code), patch.dict(sys.modules, modules), patch.object(sys, 'path', sys.path[:]), \
                    patch.object(runner.runpy, 'run_path', execute):
                self.assertEqual(runner.run(''), runner.error_frame(code, line))

    def test_service_forwards_only_bounded_errors(self):
        frame = runner.error_frame('KEY', 3)
        for failure, expected in ((BuildError('KEY', 3), frame),
                                  (ValueError('secret'), runner.error_frame('PROTOCOL')),
                                  (OSError('secret'), runner.error_frame('SANDBOX')),
                                  (subprocess.TimeoutExpired('secret', 1), runner.error_frame('TIMEOUT'))):
            output = BytesIO()
            with patch.object(service, 'build', side_effect=failure), \
                    patch.object(sys, 'stdin', SimpleNamespace(buffer=BytesIO(SOURCE.encode()))), \
                    patch.object(sys, 'stdout', SimpleNamespace(buffer=output)):
                service.main()
            self.assertEqual(output.getvalue(), expected)

    def test_projection_changes_with_view(self):
        points = [(0, 0, 0), (1, 0, 0), (1, 2, 1), (0, 1, 2)]
        facets = [(0, 1, 2), (0, 2, 3)]
        images = [render(points, facets, view) for view in VIEWS]
        self.assertTrue(all(image.startswith(PNG) for image in images))
        self.assertGreater(len(set(images)), 1)

    def test_python_requires_opt_in(self):
        request = {"operation": "build_python", "source": SOURCE, "parent_model_id": None}
        self.assertEqual(dispatch(json.dumps(request), SimpleNamespace(sandbox=None, build=None))["status"],
                         "unavailable")


@unittest.skipUnless(hasattr(socketserver, "UnixStreamServer"), "Nécessite un socket Unix")
class SandboxStorageTest(unittest.TestCase):
    def test_preview_publishes_only_png(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            model_id = "model-" + "a" * 32
            model = root / model_id
            model.mkdir()
            (model / "model.stl").write_bytes(b"test mesh")
            shares = root / "shares"
            shares.mkdir()
            received = []

            class Receiver(socketserver.BaseRequestHandler):
                def handle(self):
                    with self.request.makefile("rb") as stream:
                        received.append(stream.read())
                    self.request.sendall(PNG + b"test image")

            with socketserver.UnixStreamServer(str(root / "preview.sock"), Receiver) as server:
                thread = Thread(target=server.handle_request, daemon=True)
                thread.start()
                worker = SimpleNamespace(sandbox=server.server_address, store=root, share_dir=shares, ttl=10)
                payload = {"operation": "preview_model", "model_id": model_id, "view": "right"}
                result = dispatch(json.dumps(payload), worker)
                thread.join(timeout=2)
                self.assertEqual(received, [PREVIEW_PREFIX + b"right\ntest mesh"])
                self.assertEqual(result["status"], "shared")
                self.assertEqual(result["view"], "right")
                self.assertEqual(set(result["downloads"]), {"png"})
                self.assertEqual(len(list(shares.glob("*/*.png"))), 1)
                self.assertEqual(dispatch(json.dumps(dict(payload, view="unknown")), worker)["status"], "invalid")

    def test_isolated_script_revision_and_share(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            store = root / "models"
            shares = root / "shares"
            store.mkdir()
            shares.mkdir()
            sources = []

            class Receiver(socketserver.BaseRequestHandler):
                def handle(self):
                    with self.request.makefile("rb") as stream:
                        sources.append(stream.read().decode("utf-8"))
                    self.request.sendall(FRAME if len(sources) < 3 else FRAME[:-1])

            with socketserver.UnixStreamServer(str(root / "sandbox.sock"), Receiver) as server:
                thread = Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    worker = SimpleNamespace(sandbox=server.server_address, build=None, store=store,
                                             share_dir=shares, ttl=10)

                    def call(payload):
                        return dispatch(json.dumps(payload), worker)

                    request = {"operation": "build_python", "source": SOURCE, "parent_model_id": None}
                    first = call(request)
                    self.assertEqual(first["status"], "generated", first)
                    self.assertEqual(first["language"], "python")
                    model = first["model_id"]
                    self.assertEqual(call({"operation": "read_script", "model_id": model})["source"], SOURCE)
                    updated = SOURCE.replace("30", "40")
                    result = call(dict(request, source=updated, parent_model_id=model))
                    self.assertNotEqual(result["model_id"], model)
                    self.assertEqual(result["parent_model_id"], model)
                    self.assertEqual(set(call(model)["downloads"]), {"stl", "step", "fcstd", "python"})
                    self.assertEqual(call(request)["status"], "failed")
                    self.assertEqual(sources, [SOURCE, updated, SOURCE])
                    self.assertEqual(len(list(store.iterdir())), 2)
                finally:
                    server.shutdown()
                    thread.join()

    @unittest.skipUnless(os.getenv("FREECAD_TEST_RUNTIME"), "Nécessite un runtime FreeCAD et Bubblewrap")
    def test_real_freecad_in_bubblewrap(self):
        runtime = Path(os.environ["FREECAD_TEST_RUNTIME"])
        source = "import os\nassert not os.path.exists('/run')\n" + SOURCE
        exports = dict(unpack_exports(build(source.encode(), runtime_prefix=runtime)))
        self.assertEqual(list(exports), list(NAMES))
        images = [render_preview(exports["model.stl"], view, runtime_prefix=runtime)
                  for view in ("top", "isometric")]
        self.assertTrue(all(image.startswith(PNG) for image in images))
        self.assertNotEqual(*images)
        with self.assertRaises(ValueError):
            build(b"result = None", runtime_prefix=runtime)


if __name__ == "__main__":
    unittest.main()

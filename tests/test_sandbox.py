import json
import os
from pathlib import Path
import socket
import socketserver
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
import unittest

from worker.sandbox_runner import HEADER, MAX_EXPORT_BYTES, NAMES
from worker.sandbox_service import build, unpack_exports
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

    def test_python_requires_opt_in(self):
        request = {"operation": "build_python", "source": SOURCE, "parent_model_id": None}
        self.assertEqual(dispatch(json.dumps(request), SimpleNamespace(sandbox=None, build=None))["status"],
                         "unavailable")


@unittest.skipUnless(hasattr(socketserver, "UnixStreamServer"), "Nécessite un socket Unix")
class SandboxStorageTest(unittest.TestCase):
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
        self.assertEqual([name for name, _ in unpack_exports(build(source.encode(), runtime_prefix=runtime))],
                         list(NAMES))
        with self.assertRaises(ValueError):
            build(b"result = None", runtime_prefix=runtime)


if __name__ == "__main__":
    unittest.main()

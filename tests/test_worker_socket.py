import asyncio
from importlib.util import find_spec
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from worker.socket_service import FORMATS, WorkerServer, process_request, run_worker


SERVER_DIR = Path(__file__).resolve().parents[1] / "plugin" / "librechat-freecad" / "server"
PAYLOAD = {"shape": "cylinder", "units": "cm", "parameters": {"diameter": 2.5, "height": 4}}


def fake_build(request_file, output):
    output.mkdir()
    for filename in FORMATS.values():
        (output / filename).write_bytes(b"example")


class WorkerStoreTest(unittest.TestCase):
    def test_script_diagnostics_preserve_store(self):
        from worker.sandbox_runner import error_frame
        from worker.socket_service import run_isolated

        with tempfile.TemporaryDirectory() as root:
            store = Path(root)
            result = process_request(b'', store, fake_build, source='\nresult = box(-1,2,3)')
            self.assertEqual((result['status'], result['line']), ('invalid', 2))
            for frame, code in [(error_frame('NAME', 2), 'NAME'), (b'secret', 'PROTOCOL')]:
                with patch('worker.socket_service.sandbox_exchange', return_value=frame):
                    result = process_request(b'', store, lambda f, out: run_isolated(None, f, out),
                                             source='\nresult = unknown', language='python')
                self.assertEqual(result['code'], code)
                self.assertTrue(result['hint'])
                self.assertNotIn('secret', str(result))
                if code == 'NAME':
                    self.assertEqual(result['line'], 2)
            self.assertEqual(list(store.iterdir()), [])

    def test_limits_and_errors_preserve_store(self):
        with tempfile.TemporaryDirectory() as root:
            store = Path(root)
            data = json.dumps(PAYLOAD).encode()
            with patch("worker.socket_service.MAX_MODELS", 0):
                self.assertEqual(process_request(data, store, fake_build)["status"], "unavailable")
            with patch("worker.socket_service.MAX_MODEL_BYTES", 1):
                self.assertEqual(process_request(data, store, fake_build)["status"], "failed")

            def timeout(request_file, output):
                fake_build(request_file, output)
                raise subprocess.TimeoutExpired("worker", 1)

            self.assertEqual(process_request(data, store, timeout)["status"], "failed")
            self.assertEqual(list(store.iterdir()), [])


@unittest.skipUnless(sys.platform.startswith("linux"), "Nécessite les sockets Unix sous Linux")
class WorkerSocketTest(unittest.TestCase):
    def test_stdio_worker(self):
        self.exercise_stdio(fake_build)

    def test_stdio_sharing(self):
        self.exercise_stdio(fake_build, sharing=True)

    @unittest.skipUnless(find_spec("FreeCAD"), "Nécessite un Python avec FreeCAD")
    def test_stdio_real_freecad(self):
        self.exercise_stdio(run_worker, sharing=True)

    def exercise_stdio(self, build, sharing=False):
        async def call(socket_path, store):
            params = StdioServerParameters(
                command=sys.executable, args=[str(SERVER_DIR / "main.py")],
                env={**os.environ, "FREECAD_WORKER_SOCKET": str(socket_path),
                                     "FREECAD_TEMPORARY_SHARES": "1" if sharing else "0"},
            )
            async with stdio_client(params) as (reader, writer):
                async with ClientSession(reader, writer) as session:
                    await session.initialize()
                    tools = await session.list_tools()
                    expected_tools = {"get_demo_downloads", "generate_model", "build_cad_script",
                                      "get_cad_script", "view_model_3d", "preview_drawing"}
                    viewer = next(tool for tool in tools.tools if tool.name == "view_model_3d")
                    uri = viewer.meta["ui"]["resourceUri"]
                    resource = (await session.read_resource(uri)).contents[0]
                    self.assertEqual(resource.mimeType, "text/html;profile=mcp-app")
                    self.assertIn("ui/initialize", resource.text)
                    if sharing:
                        expected_tools.update({"share_model", "share_viewer"})
                    self.assertEqual({tool.name for tool in tools.tools}, expected_tools)
                    invalid = await session.call_tool("generate_model", PAYLOAD | {"parameters": {"diameter": 2}})
                    self.assertFalse(invalid.isError, invalid)
                    self.assertEqual(json.loads(invalid.content[0].text)["status"], "invalid")
                    self.assertEqual(list(store.iterdir()), [])
                    response = await session.call_tool("generate_model", PAYLOAD)
                    self.assertFalse(response.isError)
                    result = json.loads(response.content[0].text)
                    self.assertEqual(result["status"], "generated", result)
                    self.assertEqual(result["parameters"], {"diameter": 25, "height": 40})
                    self.assertFalse(result["downloads_available"])
                    self.assertNotIn(str(store), str(result))
                    self.assertEqual({file.name for file in (store / result["model_id"]).iterdir()},
                                     set(FORMATS.values()))
                    view = await session.call_tool("view_model_3d", {"model_id": result["model_id"]})
                    self.assertFalse(view.isError, view)
                    self.assertIn("stl_base64", view.meta)
                    self.assertNotIn("stl_base64", view.content[0].text)
                    self.assertNotIn("stl_base64", view.structuredContent)
                    if sharing:
                        self.assertEqual(list(public.iterdir()), [])
                        args = {"model_id": result["model_id"]}
                        first = await session.call_tool("share_model", args)
                        second = await session.call_tool("share_model", args)
                        a, b = (json.loads(reply.content[0].text) for reply in (first, second))
                        self.assertEqual(a["status"], "shared")
                        self.assertEqual(b["status"], "shared")
                        self.assertNotEqual(a["downloads"], b["downloads"])
                        self.assertEqual(len(list(public.iterdir())), 2)
                        self.assertEqual(len(list(store.iterdir())), 1)
                    if build is run_worker:
                        source = "# Maison en A\nresult = prism('xz', [(0, 0), (100, 0), (50, 120)], 100)\n"

                        async def script_call(tool, arguments):
                            reply = await session.call_tool(tool, arguments)
                            self.assertFalse(reply.isError, reply)
                            return json.loads(reply.content[0].text)

                        first = await script_call("build_cad_script", {"source": source})
                        self.assertEqual(first["status"], "generated", first)
                        previous = first["model_id"]
                        self.assertEqual((await script_call("get_cad_script", {"model_id": previous}))["source"], source)
                        updated = source.replace("120", "140")
                        second = await script_call("build_cad_script", {"source": updated, "parent_model_id": previous})
                        self.assertEqual(second["status"], "generated", second)
                        self.assertNotEqual(previous, second["model_id"])
                        self.assertEqual(second["parent_model_id"], previous)
                        self.assertEqual((store / previous / "model.py").read_bytes(), source.encode())
                        self.assertEqual((store / second["model_id"] / "model.py").read_bytes(), updated.encode())
                        if sharing:
                            link = await script_call("share_model", {"model_id": previous})
                            url = link["downloads"]["python"]["url"]
                            self.assertEqual((public / url.split("/", 1)[1]).read_bytes(), source.encode())
                    socket_path.unlink()
                    offline = await session.call_tool("generate_model", PAYLOAD)
                    self.assertEqual(json.loads(offline.content[0].text)["status"], "unavailable")

        with tempfile.TemporaryDirectory() as root:
            socket_path = Path(root) / "worker.sock"
            store = Path(root) / "models"
            store.mkdir()
            public = Path(root) / "public"
            public.mkdir()
            with WorkerServer(socket_path, store, build, share_dir=public if sharing else None) as server:
                thread = Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    asyncio.run(asyncio.wait_for(call(socket_path, store), timeout=40))
                finally:
                    server.shutdown()
                    thread.join()

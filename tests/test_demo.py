import asyncio
from functools import partial
from html.parser import HTMLParser
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
import tempfile
from threading import Thread
import unittest

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client



SERVER_DIR = Path(__file__).resolve().parents[1] / "plugin" / "librechat-freecad" / "server"
sys.path.insert(0, str(SERVER_DIR))
from demo_files import BOX_DOWNLOADS, downloads

from serve_demo import DemoHandler


class DemoTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name) / "demo"
        self.data.mkdir()

    def create_fixture(self):
        for filename, _ in BOX_DOWNLOADS.values():
            (self.data / filename).write_bytes(filename.encode())

    def test_incomplete_bundle_has_no_links(self):
        self.create_fixture()
        (self.data / "demo-box.step").write_bytes(b"")
        self.assertEqual(downloads(self.data)["status"], "unavailable")
        self.assertNotIn("downloads", downloads(self.data))

    def test_mcp_stdio(self):
        async def call():
            params = StdioServerParameters(
                command=sys.executable,
                args=[str(SERVER_DIR / "main.py")],
                env={**os.environ, "FREECAD_PLUGIN_DATA": str(self.data.parent)},
            )
            async with stdio_client(params) as (reader, writer):
                async with ClientSession(reader, writer) as session:
                    await session.initialize()
                    tools = await session.list_tools()
                    self.assertEqual([tool.name for tool in tools.tools], ["get_demo_downloads"])
                    result = await session.call_tool("get_demo_downloads", {})
                    self.assertFalse(result.isError)
                    self.assertEqual(json.loads(result.content[0].text)["status"], "unavailable")
                    self.create_fixture()
                    result = await session.call_tool("get_demo_downloads", {})
                    self.assertFalse(result.isError)
                    self.assertEqual(json.loads(result.content[0].text), downloads(self.data))

        asyncio.run(asyncio.wait_for(call(), timeout=30))


    def test_mcp_stdio_static_downloads(self):
        async def call():
            params = StdioServerParameters(
                command=sys.executable,
                args=[str(SERVER_DIR / "main.py")],
                env={**os.environ, "FREECAD_DEMO_STATIC_DIR": str(self.data)},
            )
            async with stdio_client(params) as (reader, writer):
                async with ClientSession(reader, writer) as session:
                    await session.initialize()
                    self.create_fixture()
                    result = await session.call_tool("get_demo_downloads", {})
                    self.assertFalse(result.isError)
                    expected = {
                        "status": "ready",
                        "summary": "Boîte de démonstration de 20 × 15 × 10 mm",
                        "downloads": {
                            "stl": {"filename": "demo-box.stl", "url": "librechat-freecad-demo/demo-box.stl"},
                            "step": {"filename": "demo-box.step", "url": "librechat-freecad-demo/demo-box.step"},
                            "fcstd": {"filename": "demo-box.FCStd", "url": "librechat-freecad-demo/demo-box.FCStd"},
                        },
                        "available_formats": ["STL", "STEP", "FCStd"],
                    }
                    self.assertEqual(json.loads(result.content[0].text), expected)
                    (self.data / "downloads.html").write_text("<!doctype html>", encoding="utf-8")
                    result = await session.call_tool("get_demo_downloads", {})
                    self.assertEqual(json.loads(result.content[0].text), {
                        **expected, "download_page": "librechat-freecad-demo/downloads.html",
                    })
                    (self.data / "demo-box.stl").unlink()
                    result = await session.call_tool("get_demo_downloads", {})
                    payload = json.loads(result.content[0].text)
                    self.assertEqual(payload["status"], "unavailable")
                    self.assertNotIn("download_page", payload)
                    self.assertNotIn("downloads", payload)

        asyncio.run(asyncio.wait_for(call(), timeout=30))

    def test_static_download_page_lists_only_bundled_files(self):
        class Links(HTMLParser):
            def handle_starttag(self, tag, attrs):
                if tag == "a":
                    links.append(dict(attrs))

        links = []
        native = SERVER_DIR.parents[2] / "deploy" / "native"
        Links().feed((native / "downloads.html").read_text(encoding="utf-8"))
        self.assertEqual(links, [
            {"href": filename, "download": filename} for filename, _ in BOX_DOWNLOADS.values()
        ])
        for link in links:
            self.assertGreater((native / "demo" / link["href"]).stat().st_size, 0)

    def test_http_downloads_and_allowlist(self):
        self.create_fixture()
        (self.data / "other.txt").write_text("not exposed")
        with ThreadingHTTPServer(("127.0.0.1", 0), partial(DemoHandler, data_dir=self.data)) as server:
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                conn = HTTPConnection(*server.server_address, timeout=5)
                try:
                    for filename, mime in BOX_DOWNLOADS.values():
                        for method in ("GET", "HEAD"):
                            conn.request(method, f"/downloads/{filename}")
                            response = conn.getresponse()
                            self.assertEqual(response.status, 200)
                            self.assertEqual(response.getheader("Content-Type"), mime)
                            self.assertEqual(response.getheader("Content-Disposition"),
                                             f'attachment; filename="{filename}"')
                            self.assertEqual(response.read(), filename.encode() if method == "GET" else b"")
                    for path in ("/", "/downloads/other.txt", "/downloads/../other.txt"):
                        conn.request("GET", path)
                        response = conn.getresponse()
                        self.assertEqual(response.status, 404)
                        response.read()
                finally:
                    conn.close()
            finally:
                server.shutdown()
                thread.join()


if __name__ == "__main__":
    unittest.main()

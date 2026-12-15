import json
from pathlib import Path
import sys
import tempfile
import unittest

from starlette.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugin" / "librechat-freecad" / "server"))
from demo_files import BOX_DOWNLOADS
from remote import create_app


class RemoteTest(unittest.TestCase):
    def test_authenticated_mcp_and_public_demo_downloads(self):
        for prefix in ("", "/freecad"):
            with self.subTest(prefix=prefix):
                self.check_endpoints(prefix)

    def check_endpoints(self, prefix):
        origin = "https://chat.example.com"
        url = origin + prefix
        endpoint = prefix + "/mcp"
        token = "1" * 64
        with tempfile.TemporaryDirectory() as directory:
            data_dir = Path(directory)
            for name, _ in BOX_DOWNLOADS.values():
                (data_dir / name).write_bytes(name.encode())
            (data_dir / "private.txt").write_text("not served")
            with TestClient(create_app(url, token, data_dir), base_url=origin) as client:
                headers = {"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream",
                                           "Origin": origin}
                request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                           "params": {"name": "get_demo_downloads", "arguments": {}}}
                self.assertEqual(client.post(endpoint, json=request).status_code, 401)
                self.assertEqual(client.post(endpoint, json=request, headers={**headers, "Authorization": "Bearer wrong"}).status_code, 401)
                self.assertEqual(client.post(endpoint, json=request, headers={**headers, "Host": "other.example.com"}).status_code, 421)
                response = client.post(endpoint, json=request, headers=headers)
                self.assertEqual(response.status_code, 200, response.text)
                payload = json.loads(response.json()["result"]["content"][0]["text"])
                self.assertEqual(payload["status"], "ready")
                self.assertEqual(set(payload["downloads"]), set(BOX_DOWNLOADS))
                for record in payload["downloads"].values():
                    name = record["filename"]
                    self.assertEqual(record["url"], f"{url}/downloads/{name}")
                    response = client.get(record["url"])
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.content, name.encode())
                    self.assertEqual(response.headers["Content-Disposition"], f'attachment; filename="{name}"')
                self.assertEqual(client.get(prefix + "/downloads/private.txt").status_code, 404)
                self.assertEqual(client.get(prefix + "/healthz").status_code, 200)
                if prefix:
                    self.assertEqual(client.post("/mcp", json=request, headers=headers).status_code, 404)

    def test_rejects_invalid_deployment_settings(self):
        with self.assertRaisesRegex(ValueError, "HTTPS"):
            create_app("http://cad.example.com", "1" * 64, Path("."))
        with self.assertRaisesRegex(ValueError, "TOKEN"):
            create_app("https://cad.example.com", "dev", Path("."))

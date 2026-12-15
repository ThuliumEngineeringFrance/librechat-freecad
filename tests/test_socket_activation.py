import importlib.util
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest


ACTIVATE = shutil.which("systemd-socket-activate")


@unittest.skipUnless(ACTIVATE and sys.platform.startswith("linux"), "Nécessite systemd-socket-activate sous Linux")
class SocketActivationTest(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec("FreeCAD"), "Nécessite un Python avec FreeCAD")
    def test_systemd_passes_listener_to_worker(self):
        with tempfile.TemporaryDirectory() as root:
            endpoint = Path(root) / "worker.sock"
            store = Path(root) / "models"
            with subprocess.Popen(
                [ACTIVATE, "-E", "PYTHONPATH", "-E", "LD_LIBRARY_PATH", "-l", str(endpoint),
                 sys.executable, "-m", "worker.socket_service",
                 "--systemd", str(endpoint), str(store)],
                env={key: value for key, value in os.environ.items() if key not in {"DISPLAY", "WAYLAND_DISPLAY"}},
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            ) as service:
                try:
                    for _ in range(100):
                        if endpoint.is_socket() or service.poll() is not None:
                            break
                        time.sleep(0.02)
                    self.assertTrue(endpoint.is_socket())
                    with socket.socket(socket.AF_UNIX) as client:
                        client.settimeout(30)
                        client.connect(str(endpoint))
                        request = {"shape": "box", "units": "mm", "parameters": {"length": 20, "width": 15, "height": 10}}
                        client.sendall(json.dumps(request).encode() + b"\n")
                        with client.makefile("rb") as reply:
                            result = json.loads(reply.readline())
                    self.assertEqual(result["status"], "generated", result)
                    self.assertEqual({file.name for file in (store / result["model_id"]).iterdir()},
                                     {"model.stl", "model.step", "model.FCStd"})
                    self.assertEqual(store.stat().st_mode & 0o777, 0o700)
                finally:
                    service.terminate()
                    service.communicate(timeout=5)

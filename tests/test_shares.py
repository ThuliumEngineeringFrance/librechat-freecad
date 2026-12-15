import json
import os
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from base64 import b64encode

from worker.socket_service import dispatch, MAX_VIEW_STL_BYTES

from worker.shares import FORMATS, prune, publish


class ShareTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.store = root / "private"
        self.model = self.store / ("model-" + "a" * 32)
        self.model.mkdir(parents=True)
        self.public = root / "public"
        self.public.mkdir()
        for fmt, name in FORMATS.items():
            (self.model / name).write_text(fmt, encoding="utf-8")
        (self.model / "private.json").touch()

    def test_script_models_never_enter_host_drawing_process(self):
        from worker.cad_script import SOURCE_NAME
        server = SimpleNamespace(store=self.store, share_dir=self.public, ttl=10)
        (self.model / SOURCE_NAME).write_text('result = None')
        with patch('worker.socket_service.subprocess.run') as run:
            result = dispatch(json.dumps({'operation': 'share_viewer', 'model_id': self.model.name}), server)
            self.assertEqual(result['status'], 'shared')
            plan = dict(operation='preview_drawing', model_id=self.model.name, size='A4', add=[], remove=[], reset=False)
            self.assertEqual(dispatch(json.dumps(plan), server)['status'], 'unavailable')
            for invalid in [dict(size='../'), dict(add=['foo']), dict(add=['width'], remove=['width']),
                            dict(model_id='../'), dict(reset=1)]:
                self.assertEqual(dispatch(json.dumps(plan | invalid), server)['status'], 'invalid')
            run.assert_not_called()

    def test_viewer_only_shares_page_with_encoded_mesh_and_static_script(self):
        server = SimpleNamespace(store=self.store, share_dir=None, ttl=10)
        request = '{"operation":"share_viewer","model_id":"%s"}' % self.model.name
        self.assertEqual(dispatch(request, server)['status'], 'unavailable')
        server.share_dir = self.public
        mesh = self.model / FORMATS['stl']
        mesh.write_bytes(bytes(MAX_VIEW_STL_BYTES + 1))
        self.assertEqual(dispatch(request, server)['status'], 'unavailable')
        self.assertEqual(list(self.public.iterdir()), [])
        data = b'</script><script>unexpected()</script>'
        mesh.write_bytes(data)
        result = dispatch(request, server)
        self.assertNotIn('downloads', result)
        folder, = self.public.iterdir()
        self.assertEqual(result['viewer_url'], f'librechat-freecad-shares/{folder.name}/live/viewer.html')
        self.assertEqual(result['expires_in_minutes'], 60)
        live = folder / 'live'
        self.assertEqual({p.name for p in live.iterdir()}, {'viewer.html', 'viewer.js', 'manifest.json', 'mesh-1.txt'})
        self.assertNotIn(data, (live / 'viewer.html').read_bytes())
        self.assertNotIn(data, (live / 'viewer.js').read_bytes())
        self.assertEqual((live / 'mesh-1.txt').read_bytes(), b64encode(data))
        prune(self.public, now=result['expires_in_minutes'] * 60 + folder.stat().st_mtime)
        self.assertFalse(folder.exists())

    def test_live_session_follows_only_current_parent_until_expiry(self):
        def build(request, output):
            output.mkdir()
            for name in FORMATS.values():
                (output / name).write_bytes(b'new mesh')

        server = SimpleNamespace(store=self.store, share_dir=self.public, ttl=10, build=build)
        session = dispatch(json.dumps({'operation': 'share_viewer', 'model_id': self.model.name}), server)
        folder, = self.public.iterdir()
        expiry = folder.stat().st_mtime
        manifest = folder / 'live/manifest.json'
        payload = {'shape': 'box', 'units': 'mm', 'parameters': {'length': 10, 'width': 20, 'height': 5}}
        dispatch(json.dumps(payload).encode(), server)
        self.assertEqual(json.loads(manifest.read_text())['revision'], 1)
        payload['parent_model_id'] = self.model.name
        child = dispatch(json.dumps(payload), server)
        self.assertEqual(child['status'], 'generated', child)
        self.assertEqual(child['viewer_url'], session['viewer_url'])
        self.assertEqual(json.loads(manifest.read_text())['revision'], 2)
        self.assertEqual(folder.stat().st_mtime, expiry)
        self.assertFalse((folder / 'live/mesh-1.txt').exists())
        dispatch(json.dumps(payload), server)
        self.assertEqual(json.loads(manifest.read_text())['revision'], 2)
        os.utime(folder, (1000, 1000))
        payload['parent_model_id'] = child['model_id']
        expired = dispatch(json.dumps(payload), server)
        self.assertEqual(expired['status'], 'generated')
        self.assertNotIn('viewer_url', expired)
        self.assertEqual(json.loads(manifest.read_text())['revision'], 2)

    def test_expire_and_republish_without_regeneration(self):
        first = publish(self.store, self.public, 10, self.model.name, clock=lambda: 1000)
        self.assertEqual(first["status"], "shared")
        old = next(self.public.iterdir())
        self.assertRegex(old.name, r"^[a-f0-9]{48}$")
        self.assertEqual({path.name for path in old.iterdir()}, set(FORMATS.values()))
        for fmt, name in FORMATS.items():
            self.assertEqual(first["downloads"][fmt]["url"], f"librechat-freecad-shares/{old.name}/{name}")
            self.assertEqual((old / name).read_text(encoding="utf-8"), fmt)
        prune(self.public, now=1599)
        self.assertTrue(old.exists())
        prune(self.public, now=1600)
        self.assertFalse(old.exists())
        self.assertTrue(self.model.is_dir())
        second = publish(self.store, self.public, 10, self.model.name, clock=lambda: 1700)
        self.assertNotEqual(first["downloads"], second["downloads"])
        self.assertEqual(second["status"], "shared")
        self.assertFalse(old.exists())

    def test_reject_invalid_missing_disabled_and_incomplete_models(self):
        for invalid in ("../../outside", self.model.name + "/", None):
            self.assertEqual(publish(self.store, self.public, 10, invalid)["status"], "invalid")
        self.assertEqual(publish(self.store, None, 10, self.model.name)["status"], "unavailable")
        (self.model / "model.stl").unlink()
        self.assertEqual(publish(self.store, self.public, 10, self.model.name)["status"], "unavailable")
        self.assertEqual(list(self.public.iterdir()), [])

    @unittest.skipUnless(os.name == "posix", "Nécessite des liens symboliques POSIX")
    def test_never_publish_symlinks_or_follow_them_in_cleanup(self):
        alias = self.store / ("model-" + "b" * 32)
        alias.symlink_to(self.model, target_is_directory=True)
        self.assertEqual(publish(self.store, self.public, 10, alias.name)["status"], "unavailable")
        public_alias = self.public / ("c" * 48)
        public_alias.symlink_to(self.model, target_is_directory=True)
        unrelated = self.public / "unrelated"
        unrelated.mkdir()
        prune(self.public, now=10**12)
        self.assertTrue(unrelated.exists())
        self.assertTrue(public_alias.is_symlink())
        self.assertTrue(self.model.exists())

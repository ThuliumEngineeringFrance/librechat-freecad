import base64
import json
import os
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from worker.preview_renderer import PNG
from worker.socket_service import dispatch

SERVER = Path(__file__).resolve().parents[1] / 'plugin/librechat-freecad/server'
MODEL = 'model-' + 'a' * 32


class AutomaticPreviewTest(unittest.IsolatedAsyncioTestCase):
    async def test_inline_drawing_without_sharing(self):
        encoded = base64.b64encode(PNG + bytes(40000)).decode()

        async def submit(socket, payload, **kwargs):
            self.assertEqual(payload, dict(operation='preview_drawing', model_id=MODEL, size='A3',
                                           add=['spacing_x'], remove=[], reset=False))
            self.assertGreater(kwargs['reply_limit'], len(encoded))
            return {'status': 'ready', 'dimensions': ['spacing_x'], 'png_base64': encoded}

        with patch.dict(os.environ, FREECAD_WORKER_SOCKET='test', FREECAD_TEMPORARY_SHARES='0',
                        FREECAD_PYTHON_SANDBOX='0'), patch.object(sys, 'path', [str(SERVER), *sys.path]), \
                patch('worker_client.submit_model', submit):
            tools = runpy.run_path(str(SERVER / 'main.py'))
            response = await tools['mcp'].call_tool('preview_drawing', {
                'model_id': MODEL, 'size': 'A3', 'add': ['spacing_x']})
            text, image = response.content
            self.assertEqual(image.data, encoded)
            self.assertEqual(image.mimeType, 'image/png')
            self.assertNotIn('png_base64', response.structuredContent)
            self.assertEqual(json.loads(text.text), response.structuredContent)

    async def test_revision_link_after_image(self):
        url = 'librechat-freecad-shares/test/live/viewer.html'
        published = []

        async def submit(socket, payload, **kwargs):
            if payload.get('operation') == 'inline_preview':
                return {'status': 'ready', 'png_base64': base64.b64encode(PNG).decode()}
            if payload.get('operation') == 'share_viewer':
                published.append(payload['model_id'])
                return {'status': 'shared', 'viewer_url': url, 'expires_in_minutes': 60}
            result = {'status': 'generated', 'model_id': MODEL}
            if published:
                result['viewer_url'] = url
            return result

        with patch.dict(os.environ, FREECAD_WORKER_SOCKET='test', FREECAD_AUTO_VIEWER='1',
                        FREECAD_TEMPORARY_SHARES='1', FREECAD_PYTHON_SANDBOX='1'), patch.object(
                sys, 'path', [str(SERVER), *sys.path]), patch('worker_client.submit_model', submit):
            generate = runpy.run_path(str(SERVER / 'main.py'))['generate_model']
            initial = await generate('box', 'mm', {})
            self.assertNotIn('viewer_url', initial.structuredContent)
            self.assertFalse(published)
            for _ in range(2):
                response = await generate('box', 'mm', {}, parent_model_id=MODEL)
                _, image, link = response.content
                self.assertEqual(image.type, 'image')
                self.assertEqual(link.text, f'[Voir en 3D]({url})')
            self.assertEqual(published, [MODEL])

    async def test_generation_and_revisions_attach_private_image(self):
        image = PNG + bytes(40000)
        with TemporaryDirectory() as tmp, patch.dict(os.environ, FREECAD_WORKER_SOCKET='test',
                FREECAD_PYTHON_SANDBOX='1', FREECAD_TEMPORARY_SHARES='0'), patch.object(
                sys, 'path', [str(SERVER), *sys.path]), patch('worker.socket_service.sandbox_exchange', return_value=image) as render:
            worker = SimpleNamespace(store=Path(tmp), sandbox='test', share_dir=None)
            model = worker.store / MODEL
            model.mkdir()
            (model / 'model.stl').write_bytes(b'mesh')

            async def submit(socket, payload, **kwargs):
                if payload.get('operation') != 'inline_preview':
                    return {'status': 'generated', 'model_id': MODEL}
                result = dispatch(json.dumps(payload), worker)
                self.assertLess(len(json.dumps(result)), kwargs['reply_limit'])
                return result

            with patch('worker_client.submit_model', submit):
                tools = runpy.run_path(str(SERVER / 'main.py'))
                for name, args in [('generate_model', ('box', 'mm', {})),
                                   ('build_cad_script', ('source', MODEL)),
                                   ('build_freecad_python', ('source', MODEL))]:
                    response = await tools[name](*args)
                    text, picture = response.content
                    self.assertEqual(json.loads(text.text), {'status': 'generated', 'model_id': MODEL})
                    self.assertEqual(response.structuredContent, json.loads(text.text))
                    self.assertEqual(picture.mimeType, 'image/png')
                    self.assertEqual(base64.b64decode(picture.data), image)
                    self.assertTrue(render.call_args.args[1].endswith(b'isometric\nmesh'))
                render.side_effect = TimeoutError()
                response = await tools['generate_model']('box', 'mm', {})
                self.assertEqual(response.structuredContent['model_id'], MODEL)
                self.assertIn('preview_error', response.structuredContent)
                self.assertEqual(len(response.content), 1)

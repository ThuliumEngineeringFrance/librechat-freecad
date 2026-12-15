"""Exercise the viewer in a sandboxed iframe with a simulated MCP Apps host."""

from base64 import b64encode
from pathlib import Path
from struct import pack
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

from playwright.sync_api import sync_playwright

VIEWER = Path(__file__).resolve().parents[1] / 'plugin/librechat-freecad/server/model-viewer.html'


def check(page):
    page.set_default_timeout(5000)
    page.set_content('<iframe sandbox="allow-scripts"></iframe>')
    page.evaluate('''html => {
        const frame = document.querySelector('iframe');
        window.send = msg => frame.contentWindow.postMessage({jsonrpc:'2.0', ...msg}, '*');
        window.addEventListener('message', ({data}) => {
            if (data.method === 'ui/initialize') send({id:data.id, result:{protocolVersion:data.params.protocolVersion}});
            if (data.method === 'ui/notifications/initialized') window.ready = true;
        });
        frame.srcdoc = html;
    }''', VIEWER.read_text(encoding='utf-8'))
    page.wait_for_function('window.ready === true')
    frame = page.frames[1]
    pixels = "() => document.querySelector('canvas').toDataURL()"
    frame.wait_for_function('document.querySelector("canvas").height === document.querySelector("canvas").clientHeight')
    blank = frame.evaluate(pixels)

    def deliver(mesh):
        page.evaluate('''stl_base64 => send({method:'ui/notifications/tool-result',
            params:{_meta:{stl_base64}}})''', b64encode(mesh).decode('ascii'))

    for mesh in (b'solid test\nvertex 0 0 0\nvertex 1 0 0\nvertex 0 1 0\nendsolid test',
                 pack('<80xI12fH', 1, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0)):
        deliver(mesh)
        frame.get_by_text('contrôle visuel').wait_for()
        frame.wait_for_function(f'prev => ({pixels})() !== prev', arg=blank)
        initial = frame.evaluate(pixels)
        frame.locator('#view').press('ArrowRight')
        frame.wait_for_function(f'prev => ({pixels})() !== prev', arg=initial)
        deliver(b'invalid')
        frame.get_by_text('Format STL non reconnu').wait_for()
        frame.wait_for_function(f'prev => ({pixels})() === prev', arg=blank)


def check_online(page):
    sys.path.insert(0, str(VIEWER.parents[3]))
    from worker.socket_service import share_viewer, sync_viewer

    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        public = root / 'public'
        worker = SimpleNamespace(store=root, share_dir=public / 'librechat-freecad-shares', ttl=10)
        worker.share_dir.mkdir(parents=True)
        model = root / ('model-' + 'a' * 32)
        model.mkdir()
        (model / 'model.stl').write_bytes(b'solid test\nvertex 0 0 0\nvertex 1 0 0\nvertex 0 1 0\nendsolid test')
        result = share_viewer(worker, model.name)
        page.set_default_timeout(5000)
        downloads = []
        page.on('download', downloads.append)
        handler = partial(SimpleHTTPRequestHandler, directory=str(public))
        with ThreadingHTTPServer(('127.0.0.1', 0), handler) as server:
            Thread(target=server.serve_forever, daemon=True).start()
            try:
                url = f"http://127.0.0.1:{server.server_port}/{result['viewer_url']}"
                assert page.goto(url).ok
                page.get_by_text('Synchronisé').wait_for()
                page.wait_for_function("document.querySelector('canvas').getContext('2d').getImageData(0,0,1200,360).data.some(v => v)")
                initial = page.locator('#view').evaluate('el => el.toDataURL()')
                page.locator('#in').click()
                page.wait_for_function("prev => document.querySelector('canvas').toDataURL() !== prev", arg=initial)
                page.locator('#sync').click()
                child = root / ('model-' + 'b' * 32)
                child.mkdir()
                (child / 'model.stl').write_bytes((model / 'model.stl').read_bytes().replace(b'1 0 0', b'2 0 0'))
                sync_viewer(worker, model.name, {'status': 'generated', 'model_id': child.name})
                page.get_by_text('En pause').wait_for()
                page.locator('#sync').click()
                page.get_by_text('vue 2').wait_for()
                assert page.evaluate('zoom') == 1.2
                with page.expect_popup() as popup:
                    page.locator('#popup').click()
                popup.value.get_by_text('vue 2').wait_for()
                next_model = root / ('model-' + 'c' * 32)
                next_model.mkdir()
                (next_model / 'model.stl').write_bytes((model / 'model.stl').read_bytes())
                sync_viewer(worker, child.name, {'status': 'generated', 'model_id': next_model.name})
                popup.value.get_by_text('vue 3').wait_for(timeout=6000)
                popup.value.close()
            finally:
                server.shutdown()
        assert not downloads



if __name__ == '__main__':
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        check(browser.new_page())
        check_online(browser.new_page())
        browser.close()

"""Exercise the viewer in a sandboxed iframe with a simulated MCP Apps host."""

from base64 import b64encode
from pathlib import Path
from struct import pack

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


if __name__ == '__main__':
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        check(browser.new_page())
        browser.close()

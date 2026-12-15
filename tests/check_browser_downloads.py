"""Optional Chromium smoke test for the public demo (not LibreChat end-to-end)."""

from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from shutil import copy2
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.sync_api import sync_playwright


NATIVE = Path(__file__).resolve().parents[1] / "deploy" / "native"
FILES = {"STL": "demo-box.stl", "STEP": "demo-box.step", "FCStd": "demo-box.FCStd"}
PAGE = "librechat-freecad-demo/downloads.html"


def prepare_site(root: Path, base: str) -> None:
    site = root / base.strip("/")
    assets = site / Path(PAGE).parent
    assets.mkdir(parents=True)
    copy2(NATIVE / "downloads.html", assets)
    for filename in FILES.values():
        copy2(NATIVE / "demo" / filename, assets)
    chat = site / "c"
    chat.mkdir()
    # Mirror the base tag and relative Markdown anchor used by LibreChat, not its UI.
    (chat / "test.html").write_text(
        f'<!doctype html><meta charset="utf-8"><base href="{base}">'
        f'<a href="{PAGE}" target="_blank">Téléchargements FreeCAD</a>'
        + "".join(
            f'<a href="{Path(PAGE).parent.as_posix()}/{filename}" target="_blank">Lien direct {label}</a>'
            for label, filename in FILES.items()
        ),
        encoding="utf-8",
    )


def check_download(download, filename: str) -> None:
    assert download.suggested_filename == filename
    assert download.path().read_bytes() == (NATIVE / "demo" / filename).read_bytes()


def main() -> None:
    bases = ("/", "/chat/")
    with TemporaryDirectory() as tmp:
        for base in bases:
            prepare_site(Path(tmp), base)
        handler = partial(SimpleHTTPRequestHandler, directory=tmp)
        with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch()
                    try:
                        origin = f"http://127.0.0.1:{server.server_port}"
                        for base in bases:
                            chat = browser.new_page(accept_downloads=True)
                            chat.goto(f"{origin}{base}c/test.html")
                            for label, filename in FILES.items():
                                with chat.expect_download(timeout=10_000) as event:
                                    chat.get_by_role("link", name=f"Lien direct {label}").click()
                                check_download(event.value, filename)
                            with chat.expect_popup() as popup:
                                chat.get_by_role("link", name="Téléchargements FreeCAD").click()
                            page = popup.value
                            page.wait_for_url(f"{origin}{base}{PAGE}")
                            for label, filename in FILES.items():
                                with page.expect_download() as event:
                                    page.get_by_role("link", name=f"Télécharger le {label}").click()
                                check_download(event.value, filename)
                            chat.context.close()
                    finally:
                        browser.close()
            finally:
                server.shutdown()
                thread.join()
    print("Chromium : STL, STEP et FCStd téléchargés et comparés octet par octet (racine et /chat/).")


if __name__ == "__main__":
    main()

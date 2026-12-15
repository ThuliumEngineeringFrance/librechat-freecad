"""Loopback-only download server for the three trusted demonstration files."""

import argparse
from functools import partial
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
from shutil import copyfileobj

from demo_files import BOX_DOWNLOADS, DOWNLOAD_HOST, DOWNLOAD_PORT, ROUTE_PREFIX


ROUTES = {ROUTE_PREFIX + name: (name, mime) for name, mime in BOX_DOWNLOADS.values()}


class DemoHandler(BaseHTTPRequestHandler):
    def __init__(self, *args, data_dir: Path, **kwargs):
        self.data_dir = data_dir
        super().__init__(*args, **kwargs)

    def do_GET(self):
        self.send_download(include_body=True)

    def do_HEAD(self):
        self.send_download(include_body=False)

    def send_download(self, *, include_body: bool):
        route = ROUTES.get(self.path)
        if route is None:
            self.send_error(HTTPStatus.NOT_FOUND)
            return

        name, mime = route
        path = self.data_dir / name
        if path.is_symlink() or not path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        try:
            file = path.open("rb")
        except OSError:
            self.send_error(HTTPStatus.NOT_FOUND)
            return

        with file:
            size = os.fstat(file.fileno()).st_size
            if not size:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Disposition", f'attachment; filename="{name}"')
            self.send_header("Content-Length", str(size))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if include_body:
                copyfileobj(file, self.wfile)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data_dir", type=Path, help="Répertoire des trois fichiers de démo")
    args = parser.parse_args()
    handler = partial(DemoHandler, data_dir=args.data_dir.resolve(strict=True))
    with ThreadingHTTPServer((DOWNLOAD_HOST, DOWNLOAD_PORT), handler) as server:
        print(f"Téléchargements de démo : http://{DOWNLOAD_HOST}:{DOWNLOAD_PORT}{ROUTE_PREFIX}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()

"""VPS demo: one operator-authenticated MCP endpoint and three public demo files."""

import hmac
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.requests import Request
from starlette.responses import FileResponse, PlainTextResponse
import uvicorn

from demo_files import BOX_DOWNLOADS, ROUTE_PREFIX, downloadable, downloads


def create_app(public_url: str, token: str, data_dir: Path):
    public_url = public_url.rstrip("/")
    url = urlsplit(public_url)
    if (url.scheme != "https" or not url.hostname or url.username is not None
            or "?" in public_url or "#" in public_url or url.netloc.endswith(":")
            or not re.fullmatch(r"(?:/[a-zA-Z0-9_-]+)*", url.path)):
        raise ValueError("FREECAD_PUBLIC_URL doit être une URL HTTPS avec un préfixe de chemin facultatif")
    mcp_path = url.path + "/mcp"
    origin = f"{url.scheme}://{url.netloc}"
    if not re.fullmatch(r"[0-9a-fA-F]{64}", token):
        raise ValueError("FREECAD_MCP_TOKEN doit contenir 64 caractères hexadécimaux")
    expected = b"Bearer " + token.encode("ascii")
    files = {name: mime for name, mime in BOX_DOWNLOADS.values()}
    mcp = FastMCP(
        "freecad3d", stateless_http=True, json_response=True, max_request_body_size=65536,
        streamable_http_path=mcp_path,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[url.netloc],
            allowed_origins=[origin],
        ),
    )

    @mcp.tool()
    def get_demo_downloads() -> dict:
        """Return download links for the fixed demo box: STL in mm, STEP and editable FCStd."""
        return downloads(data_dir, public_url)

    @mcp.custom_route(url.path + ROUTE_PREFIX + "{filename}", methods=["GET", "HEAD"])
    async def download(request: Request):
        name = request.path_params["filename"]
        if name not in files or not downloadable(data_dir / name):
            return PlainTextResponse("Not Found", status_code=404)
        return FileResponse(data_dir / name, media_type=files[name], filename=name,
                            headers={"X-Content-Type-Options": "nosniff"})

    @mcp.custom_route(url.path + "/healthz", methods=["GET"])
    async def health(request: Request):
        ready = all(downloadable(data_dir / name) for name in files)
        return PlainTextResponse("ok" if ready else "unavailable", status_code=200 if ready else 503)

    app = mcp.streamable_http_app()

    async def authenticated_app(scope, receive, send):
        if scope["type"] == "http" and scope["path"].rstrip("/") == mcp_path:
            headers = [value for key, value in scope["headers"] if key == b"authorization"]
            if len(headers) != 1 or not hmac.compare_digest(headers[0], expected):
                response = PlainTextResponse("Unauthorized", status_code=401)
                await response(scope, receive, send)
                return
        await app(scope, receive, send)

    return authenticated_app


if __name__ == "__main__":
    uvicorn.run(create_app(os.environ["FREECAD_PUBLIC_URL"], os.environ["FREECAD_MCP_TOKEN"],
                           Path(os.environ["FREECAD_PLUGIN_DATA"]) / "demo"),
                host=os.getenv("FREECAD_BIND_HOST", "127.0.0.1"),
                port=int(os.getenv("FREECAD_BIND_PORT", "8000")), proxy_headers=False)

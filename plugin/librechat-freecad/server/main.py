"""Minimal stdio MCP server; no FreeCAD dependency on the LibreChat host."""

import os
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from demo_files import BOX_DOWNLOADS, downloadable, downloads


STATIC_PATH = "librechat-freecad-demo"


mcp = FastMCP("freecad3d")


@mcp.tool()
def get_demo_downloads() -> dict:
    """Find the STL, STEP and FCStd downloads for the fixed FreeCAD demo box."""
    static_dir = os.environ.get("FREECAD_DEMO_STATIC_DIR")
    if static_dir:
        site_dir = Path(static_dir)
        if not all(downloadable(site_dir / filename) for filename, _ in BOX_DOWNLOADS.values()):
            return {"status": "unavailable", "message": "Les fichiers de démonstration ne sont pas installés."}
        result = {
            "status": "ready",
            "summary": "Boîte de démonstration de 20 × 15 × 10 mm",
            "downloads": {
                format_name: {"filename": filename, "url": f"{STATIC_PATH}/{filename}"}
                for format_name, (filename, _) in BOX_DOWNLOADS.items()
            },
            "available_formats": ["STL", "STEP", "FCStd"],
        }
        if downloadable(site_dir / "downloads.html"):
            result["download_page"] = f"{STATIC_PATH}/downloads.html"
        return result
    data_dir = os.environ.get("FREECAD_PLUGIN_DATA")
    if not data_dir:
        return {"status": "unavailable", "message": "FREECAD_PLUGIN_DATA n’est pas configuré."}
    return downloads(Path(data_dir) / "demo")


if __name__ == "__main__":
    mcp.run(transport="stdio")

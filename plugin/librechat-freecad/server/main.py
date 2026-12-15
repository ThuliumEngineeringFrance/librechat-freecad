"""Minimal stdio MCP server; no FreeCAD dependency on the LibreChat host."""

import os
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from demo_files import BOX_DOWNLOADS, downloadable, downloads


mcp = FastMCP("freecad3d")


@mcp.tool()
def get_demo_downloads() -> dict:
    """Find the STL, STEP and FCStd downloads for the fixed FreeCAD demo box."""
    static_dir = os.environ.get("FREECAD_DEMO_STATIC_DIR")
    if static_dir:
        site_dir = Path(static_dir)
        filenames = ["downloads.html", *(filename for filename, _ in BOX_DOWNLOADS.values())]
        if not all(downloadable(site_dir / name) for name in filenames):
            return {"status": "unavailable", "message": "Les fichiers de démonstration ne sont pas installés."}
        return {
            "status": "ready",
            "summary": "Boîte de démonstration de 20 × 15 × 10 mm",
            "download_page": "librechat-freecad-demo/downloads.html",
            "available_formats": ["STL", "STEP", "FCStd"],
        }
    data_dir = os.environ.get("FREECAD_PLUGIN_DATA")
    if not data_dir:
        return {"status": "unavailable", "message": "FREECAD_PLUGIN_DATA n’est pas configuré."}
    return downloads(Path(data_dir) / "demo")


if __name__ == "__main__":
    mcp.run(transport="stdio")

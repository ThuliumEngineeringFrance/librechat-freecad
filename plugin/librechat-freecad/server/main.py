"""Minimal stdio MCP server; no FreeCAD dependency on the LibreChat host."""

import os
from pathlib import Path
from typing import Literal

from pydantic import StrictFloat, StrictInt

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


worker_socket = os.getenv("FREECAD_WORKER_SOCKET")
if worker_socket:
    from worker_client import submit_model

    if os.getenv("FREECAD_TEMPORARY_SHARES") == "1":
        @mcp.tool()
        async def share_model(model_id: str) -> dict:
            """Publish temporary links for stored STL, STEP, FCStd and Python source if present.

            Anyone with the links can download. Call only on explicit download or sharing request.
            Use the exact model_id from generate_model; every call creates new links.
            """
            return await submit_model(worker_socket, model_id)

    @mcp.tool()
    async def build_cad_script(source: str, parent_model_id: str | None = None) -> dict:
        """Build from 3,000 bytes of restricted Python syntax, not arbitrary Python.

        In mm, write one unique name = operation(...) per line; last name must be result.
        Operations: box(length,width,height), cylinder(diameter,height),
        prism('xy'|'xz'|'yz', [(a,b), ...], length) extrudes along the remaining positive axis,
        move(shape,dx,dy,dz), cut(shape,tool), fuse(shape,other). Shapes are prior names.
        Use literal numbers, no imports, expressions, attributes, loops or other functions.
        For a revision, read the old source then send the entire new source and parent_model_id.
        """
        return await submit_model(worker_socket, {"operation": "build_script", "source": source,
                                                 "parent_model_id": parent_model_id})

    if os.getenv("FREECAD_PYTHON_SANDBOX") == "1":
        @mcp.tool()
        async def build_freecad_python(source: str, parent_model_id: str | None = None) -> dict:
            """Build a headless FreeCAD Python script in an isolated worker (5,000 UTF-8 bytes).

            Import FreeCAD and Part, and assign a valid Part.Shape containing solids to result.
            Use millimetres. Do not use GUI, network, additional packages or external files.
            Exports remain private; use share_model only when explicitly requested.
            For an update, read the previous source and submit the entire revision.
            """
            return await submit_model(worker_socket, {"operation": "build_python", "source": source,
                                                     "parent_model_id": parent_model_id})

    @mcp.tool()
    async def get_cad_script(model_id: str) -> dict:
        """Read the exact source and language of a model created with a script."""
        return await submit_model(worker_socket, {"operation": "read_script", "model_id": model_id})

    @mcp.tool()
    async def generate_model(
        shape: Literal["box", "cylinder", "plate_with_holes"],
        units: Literal["mm", "cm", "in"],
        parameters: dict[str, StrictFloat | StrictInt],
    ) -> dict:
        """Generate private CAD exports. Ask for missing dimensions. Use share_model separately for downloads.

        box: length, width, height. cylinder: diameter, height.
        plate_with_holes: length, width, thickness, hole_diameter, edge_offset_x, edge_offset_y.
        Pass only the parameters for the selected shape and use one unit for all dimensions.
        """
        return await submit_model(worker_socket, {"shape": shape, "units": units, "parameters": parameters})


if __name__ == "__main__":
    mcp.run(transport="stdio")

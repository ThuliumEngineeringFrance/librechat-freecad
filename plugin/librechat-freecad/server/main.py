"""Minimal stdio MCP server; no FreeCAD dependency on the LibreChat host."""

import json
import os
from pathlib import Path
from typing import Literal

from pydantic import StrictFloat, StrictInt

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult, ImageContent, TextContent

from demo_files import BOX_DOWNLOADS, downloadable, downloads


STATIC_PATH = "librechat-freecad-demo"
VIEWER_URI = "ui://freecad3d/model-viewer.html"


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

    async def build_with_preview(payload: dict) -> CallToolResult:
        result = await submit_model(worker_socket, payload)
        if (result.get('status') == 'generated' and payload.get('parent_model_id')
                and not result.get('viewer_url') and not result.get('viewer_error')
                and os.getenv('FREECAD_TEMPORARY_SHARES') == '1' and os.getenv('FREECAD_AUTO_VIEWER') == '1'):
            session = await submit_model(worker_socket, {'operation': 'share_viewer', 'model_id': result['model_id']})
            if session.get('status') == 'shared' and session.get('viewer_url'):
                result['viewer_url'] = session['viewer_url']
                result['viewer_expires_in_minutes'] = session['expires_in_minutes']
            else:
                result['viewer_error'] = session.get('message', 'Visualiseur indisponible.')
        images = []
        if result.get("status") == "generated" and os.getenv("FREECAD_PYTHON_SANDBOX") == "1":
            # Separate request: a rendering timeout must not lose the saved model ID.
            preview = await submit_model(worker_socket, {
                "operation": "inline_preview", "model_id": result["model_id"],
            }, reply_limit=3 * 1024 * 1024)  # 2 MiB PNG plus base64 and JSON
            if preview.get("status") == "ready" and preview.get("png_base64"):
                images.append(ImageContent(type="image", mimeType="image/png", data=preview["png_base64"]))
            else:
                result["preview_error"] = preview.get("message", "Aperçu indisponible.")
        text = TextContent(type="text", text=json.dumps(result, ensure_ascii=False))
        content = [text, *images]
        if result.get('viewer_url'):
            content.append(TextContent(type='text', text=f"[Voir en 3D]({result['viewer_url']})"))
        return CallToolResult(content=content, structuredContent=result)

    @mcp.tool()
    async def preview_drawing(
        model_id: str,
        size: Literal['A4', 'A3'] = 'A4',
        add: list[Literal['length', 'width', 'height', 'diameter', 'radius', 'hole_diameter',
                          'spacing_x', 'spacing_y', 'offset_x', 'offset_y']] | None = None,
        remove: list[Literal['length', 'width', 'height', 'diameter', 'radius', 'hole_diameter',
                             'spacing_x', 'spacing_y', 'offset_x', 'offset_y']] | None = None,
        reset: bool = False,
    ) -> CallToolResult:
        """Show a dimensioned 2D plan as an inline PNG for an existing generate_model part.

        Omit edits to view only. Add/remove dimension labels, never change geometry. Reset restores
        defaults before edits. Box/plate: length, width, height (thickness). Cylinder: diameter,
        radius, height. Plate: hole_diameter, spacing_x/y (hole centres), offset_x/y (edge to centre).
        Edits persist and update any active viewer; no new share is created.
        """
        result = await submit_model(worker_socket, {'operation': 'preview_drawing', 'model_id': model_id,
                                    'size': size, 'add': add or [], 'remove': remove or [], 'reset': reset},
                                    reply_limit=3 * 1024 * 1024)
        image = result.pop('png_base64', None)
        if result.get('status') != 'ready' or not image:
            return CallToolResult(isError=True, content=[TextContent(
                type='text', text=result.get('message', 'Plan indisponible.'))])
        return CallToolResult(content=[TextContent(type='text', text=json.dumps(result, ensure_ascii=False)),
                                      ImageContent(type='image', mimeType='image/png', data=image)],
                              structuredContent=result)

    @mcp.resource(VIEWER_URI, mime_type="text/html;profile=mcp-app")
    def model_viewer() -> str:
        template = Path(__file__).with_name("model-viewer.html")
        renderer = template.with_name("cad.min.js").read_text(encoding="utf-8")
        return template.read_text(encoding="utf-8").replace('/* CAD_RENDERER */', renderer)

    @mcp.tool(meta={"ui": {"resourceUri": VIEWER_URI, "visibility": ["model"]}})
    async def view_model_3d(model_id: str) -> CallToolResult:
        """Open an interactive 3D view of a stored STL in the chat. Does not rebuild or publish it."""
        result = await submit_model(worker_socket, {"operation": "view_mesh", "model_id": model_id},
                                    reply_limit=704 * 1024)
        mesh = result.get("stl_base64")
        if result.get("status") != "ready" or not isinstance(mesh, str):
            return CallToolResult(isError=True, content=[TextContent(
                type="text", text=result.get("message", "Le maillage 3D n’est pas disponible."))])
        return CallToolResult(content=[TextContent(type="text", text=(
            f"Vue 3D prête pour {model_id}. Ouvrir l’application dans le résultat de l’outil."
        ))], structuredContent={"model_id": model_id}, _meta={"stl_base64": mesh})

    if os.getenv("FREECAD_TEMPORARY_SHARES") == "1":
        @mcp.tool()
        async def share_viewer(model_id: str) -> dict:
            """Open a stored model online in a browser via a temporary interactive 3D viewer link.

            Only on an explicit online viewing request. Anyone with the link can access the mesh,
            available A4/A3 drawings and revisions for 60 minutes. Warn the user. For built-in
            parametric models, the Mise en plan 2D tab offers SVG and optional PDF exports.
            Return viewer_url as a Markdown link. No manual download or MCP Apps required.
            """
            return await submit_model(worker_socket, {"operation": "share_viewer", "model_id": model_id})

        @mcp.tool()
        async def share_model(model_id: str) -> dict:
            """Publish temporary links for stored STL, STEP, FCStd and Python source if present.

            Anyone with the links can download. Call only on explicit download or sharing request.
            Use the exact model_id from generate_model; every call creates new links.
            """
            return await submit_model(worker_socket, model_id)

    @mcp.tool()
    async def build_cad_script(source: str, parent_model_id: str | None = None) -> CallToolResult:
        """Build from 3,000 bytes of restricted Python syntax, not arbitrary Python.

        In mm, write one unique name = operation(...) per line; last name must be result.
        Operations: box(length,width,height), cylinder(diameter,height),
        prism('xy'|'xz'|'yz', [(a,b), ...], length) extrudes along the remaining positive axis,
        move(shape,dx,dy,dz), cut(shape,tool), fuse(shape,other). Shapes are prior names.
        Use literal numbers, no imports, expressions, attributes, loops or other functions.
        For a revision, read the old source then send the entire new source and parent_model_id.
        """
        return await build_with_preview({"operation": "build_script", "source": source,
                                         "parent_model_id": parent_model_id})

    if os.getenv("FREECAD_PYTHON_SANDBOX") == "1":
        if os.getenv("FREECAD_TEMPORARY_SHARES") == "1":
            @mcp.tool()
            async def preview_model(
                model_id: str,
                view: Literal["isometric", "top", "bottom", "front", "back", "left", "right"] = "isometric",
            ) -> dict:
                """Render the requested view of a stored model as a PNG, without rebuilding it.

                Call only on an explicit preview request: anyone with the temporary link can see the image.
                Top looks from +Z, front from -Y, right from +X; the other views are their opposites.
                """
                return await submit_model(worker_socket, {"operation": "preview_model", "model_id": model_id,
                                                         "view": view})
        @mcp.tool()
        async def build_freecad_python(source: str, parent_model_id: str | None = None) -> CallToolResult:
            """Build a headless FreeCAD Python script in an isolated worker (5,000 UTF-8 bytes).

            Import FreeCAD and Part, and assign a valid Part.Shape containing solids to result.
            Use millimetres. Do not use GUI, network, additional packages or external files.
            Exports remain private; use share_model only when explicitly requested.
            For an update, read the previous source and submit the entire revision.
            """
            return await build_with_preview({"operation": "build_python", "source": source,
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
        parent_model_id: str | None = None,
    ) -> CallToolResult:
        """Generate private CAD exports. Ask for missing dimensions. Use share_model separately for downloads.

        box: length, width, height. cylinder: diameter, height.
        plate_with_holes: length, width, thickness, hole_diameter, edge_offset_x, edge_offset_y.
        Pass all parameters in one unit. For a revision only, pass the previous model ID as
        parent_model_id. Active live viewers of that model will receive the new mesh.
        """
        payload = {"shape": shape, "units": units, "parameters": parameters}
        if parent_model_id is not None:
            payload["parent_model_id"] = parent_model_id
        return await build_with_preview(payload)


if __name__ == "__main__":
    mcp.run(transport="stdio")

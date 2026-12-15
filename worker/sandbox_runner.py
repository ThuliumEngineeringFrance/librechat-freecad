"""Run inside Bubblewrap only; source and resulting exports are untrusted."""

import os
from pathlib import Path
import runpy
import stat
import struct
import sys


NAMES = ("model.stl", "model.step", "model.FCStd")
MAX_EXPORT_BYTES = 16 * 1024 * 1024
HEADER = struct.Struct("!III")


def main():
    # Reserve the pipe for exports, not FreeCAD diagnostics or script output.
    with os.fdopen(os.dup(1), "wb") as wire:
        with open(os.devnull, "wb") as sink:
            os.dup2(sink.fileno(), 1)
        sys.path.insert(0, sys.argv[1])
        import FreeCAD
        import MeshPart
        import Part

        result = runpy.run_path("/input/model.py", run_name="__freecad_model__").get("result")
        if not isinstance(result, Part.Shape) or result.isNull() or not result.isValid() or not result.Solids:
            raise ValueError("result doit être une Part.Shape valide contenant au moins un solide")
        doc = FreeCAD.newDocument("GeneratedModel")
        try:
            obj = doc.addObject("Part::Feature", "Result")
            obj.Shape = result
            doc.recompute()
            doc.saveAs("/tmp/model.FCStd")
            result.exportStep("/tmp/model.step")
            mesh = MeshPart.meshFromShape(Shape=result, LinearDeflection=0.02,
                                          AngularDeflection=0.2, Relative=False)
            if not mesh.CountFacets or not mesh.isSolid():
                raise ValueError("Le maillage STL n’est pas fermé")
            mesh.write("/tmp/model.stl")
        finally:
            FreeCAD.closeDocument(doc.Name)

        remaining = MAX_EXPORT_BYTES
        exports = []
        for name in NAMES:
            with os.fdopen(os.open(Path("/tmp", name), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as file:
                if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
                    raise ValueError("Export non régulier")
                data = file.read(remaining + 1)
                if not data or len(data) > remaining:
                    raise ValueError("Taille des exports invalide")
                remaining -= len(data)
                exports.append(data)
        wire.write(HEADER.pack(*(len(data) for data in exports)))
        for data in exports:
            wire.write(data)


if __name__ == "__main__":
    # FreeCAD initializes its embedded console against __main__. Keep the
    # runner's own globals separate from that module.
    import types

    runner = types.ModuleType("_freecad_sandbox_runner")
    exec(compile(Path(__file__).read_bytes(), __file__, "exec"), runner.__dict__)
    runner.main()

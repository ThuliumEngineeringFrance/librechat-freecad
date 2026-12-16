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


# Standalone wire ABI: append only. Zero first word is never a valid STL size.
CODES = (
    "INIT", "SYNTAX", "NAME", "MODULE", "ATTRIBUTE", "ARGUMENT", "DIVISION",
    "INDEX", "KEY", "PYTHON", "MISSING_RESULT", "RESULT_TYPE", "NULL_SHAPE",
    "INVALID_SHAPE", "NO_SOLID", "RECOMPUTE", "FCSTD", "STEP", "STL",
    "OPEN_MESH", "SIZE", "TIMEOUT", "SANDBOX", "PROTOCOL",
)
MAX_PYTHON_BYTES = 5000
MODEL = "/input/model.py"


def error_frame(code, line=None):
    if type(line) is not int or not 1 <= line <= MAX_PYTHON_BYTES + 1:
        line = 0
    return HEADER.pack(0, CODES.index(code) + 1, line)


def python_error(exc):
    line = None
    tb = exc.__traceback__
    while tb is not None:
        if tb.tb_frame.f_code.co_filename == MODEL:
            line = tb.tb_lineno
        tb = tb.tb_next
    if isinstance(exc, SyntaxError) and exc.filename == MODEL:
        line = exc.lineno
    for kind, code in ((SyntaxError, "SYNTAX"), (NameError, "NAME"), (ImportError, "MODULE"),
                       (AttributeError, "ATTRIBUTE"), ((TypeError, ValueError), "ARGUMENT"),
                       (ZeroDivisionError, "DIVISION"), (IndexError, "INDEX"), (KeyError, "KEY")):
        if isinstance(exc, kind):
            return error_frame(code, line)
    return error_frame("PYTHON", line)


def main():
    # Reserve the pipe for exports, not FreeCAD diagnostics or script output.
    with os.fdopen(os.dup(1), "wb") as wire:
        with open(os.devnull, "wb") as sink:
            os.dup2(sink.fileno(), 1)
        response = run(sys.argv[1])
        if isinstance(response, bytes):
            wire.write(response)
        else:
            wire.write(HEADER.pack(*(len(data) for data in response)))
            for data in response:
                wire.write(data)


def run(lib):
    stage = "INIT"
    try:
        sys.path.insert(0, lib)
        import FreeCAD
        import MeshPart
        import Part

        stage = "PYTHON"
        try:
            namespace = runpy.run_path(MODEL, run_name="__freecad_model__")
        except BaseException as exc:
            return python_error(exc)
        if "result" not in namespace:
            return error_frame("MISSING_RESULT")
        result = namespace["result"]
        if not isinstance(result, Part.Shape):
            return error_frame("RESULT_TYPE")
        stage = "INVALID_SHAPE"
        if result.isNull():
            return error_frame("NULL_SHAPE")
        if not result.isValid():
            return error_frame(stage)
        if not result.Solids:
            return error_frame("NO_SOLID")
        stage = "RECOMPUTE"
        doc = FreeCAD.newDocument("GeneratedModel")
        try:
            obj = doc.addObject("Part::Feature", "Result")
            obj.Shape = result
            if doc.recompute() is False:
                return error_frame(stage)
            stage = "FCSTD"
            if doc.saveAs("/tmp/model.FCStd") is False:
                return error_frame(stage)
            stage = "STEP"
            if result.exportStep("/tmp/model.step") is False:
                return error_frame(stage)
            stage = "STL"
            mesh = MeshPart.meshFromShape(Shape=result, LinearDeflection=0.02,
                                          AngularDeflection=0.2, Relative=False)
            if not mesh.CountFacets or not mesh.isSolid():
                return error_frame("OPEN_MESH")
            if mesh.write("/tmp/model.stl") is False:
                return error_frame(stage)
        finally:
            FreeCAD.closeDocument(doc.Name)

        remaining = MAX_EXPORT_BYTES
        exports = []
        for name, stage in zip(NAMES, ("STL", "STEP", "FCSTD")):
            with os.fdopen(os.open(Path("/tmp", name), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as file:
                if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
                    return error_frame(stage)
                data = file.read(remaining + 1)
                if not data:
                    return error_frame(stage)
                if len(data) > remaining:
                    return error_frame("SIZE")
                remaining -= len(data)
                exports.append(data)
        return exports
    except BaseException:
        return error_frame(stage)


if __name__ == "__main__":
    # FreeCAD initializes its embedded console against __main__. Keep the
    # runner's own globals separate from that module.
    import types

    runner = types.ModuleType("_freecad_sandbox_runner")
    exec(compile(Path(__file__).read_bytes(), __file__, "exec"), runner.__dict__)
    runner.main()

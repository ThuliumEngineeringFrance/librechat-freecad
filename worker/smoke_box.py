"""Generate and verify a parametric FreeCAD box using a FreeCAD-enabled Python."""

import argparse
from contextlib import contextmanager
import json
import math
from pathlib import Path
import shutil
import tempfile

from .errors import BuildError


DIMS = (20, 15, 10)


def check_bounds(bounds, dims, tolerance=1e-6, origin=(0, 0, 0)):
    actual = (bounds.XMin, bounds.YMin, bounds.ZMin, bounds.XLength, bounds.YLength, bounds.ZLength)
    expected = (*origin, *dims)
    if not all(math.isclose(a, b, abs_tol=tolerance) for a, b in zip(actual, expected)):
        raise BuildError("BOUNDS")


def validate_solid(shape, line=None, operation=None):
    if shape is None or shape.isNull():
        raise BuildError("NULL_SHAPE", line, operation)
    if not shape.isValid():
        raise BuildError("INVALID_SHAPE", line, operation)
    count = len(shape.Solids)
    if count != 1:
        raise BuildError("MULTIPLE_SOLIDS" if count else "NO_SOLID", line, operation)
    if not math.isfinite(shape.Volume) or shape.Volume <= 0:
        raise BuildError("VOLUME", line, operation)


def check_solid(shape, dims, volume=None, origin=(0, 0, 0)):
    validate_solid(shape)
    check_bounds(shape.BoundBox, dims, origin=origin)
    if not math.isclose(shape.Volume, math.prod(dims) if volume is None else volume, rel_tol=1e-8):
        raise BuildError("VOLUME")


@contextmanager
def build_stage(code, line=None, operation=None):
    try:
        yield
    except BuildError:
        raise
    except Exception as exc:
        raise BuildError(code, line, operation) from exc


def export_model(folder, build, *, stem, document, deflection, angle, tolerance, edit_check=None):
    fcstd, step, stl = (str(folder / f"{stem}.{ext}") for ext in ("FCStd", "step", "stl"))
    with build_stage("INIT"):
        import FreeCAD as app
        import Mesh
        import MeshPart
        import Part

        doc = app.newDocument(document)
        try:
            with build_stage("OPERATION"):
                model, bounds, volume, origin = build(doc, app.Vector)
                name = model.Name
            with build_stage("RECOMPUTE"):
                doc.recompute()
                check_solid(model.Shape, bounds, volume, origin)
            with build_stage("FCSTD"):
                doc.saveAs(fcstd)
            with build_stage("STEP"):
                model.Shape.exportStep(step)
            with build_stage("STL"):
                MeshPart.meshFromShape(
                    Shape=model.Shape, LinearDeflection=deflection, AngularDeflection=angle, Relative=False
                ).write(stl)
        finally:
            app.closeDocument(doc.Name)

    with build_stage("CHECK_FCSTD"):
        doc = app.openDocument(fcstd)
        try:
            model = doc.getObject(name)
            check_solid(model.Shape, bounds, volume, origin)
            if edit_check:
                edit_check(doc, model)
        finally:
            app.closeDocument(doc.Name)

    with build_stage("CHECK_STEP"):
        shape = Part.Shape()
        shape.read(step)
        check_solid(shape, bounds, volume, origin)
    with build_stage("CHECK_STL"):
        mesh = Mesh.Mesh(stl)
        if not mesh.CountFacets or not mesh.isSolid():
            raise BuildError("OPEN_MESH")
        check_bounds(mesh.BoundBox, bounds, tolerance=tolerance, origin=origin)
    print("FreeCAD", ".".join(app.Version()[:3]))


def generate(folder):
    def build(doc, vector):
        box = doc.addObject("Part::Box", "Box")
        box.Length, box.Width, box.Height = DIMS
        return box, DIMS, math.prod(DIMS), (0, 0, 0)

    def edit_check(doc, box):
        box.Length = DIMS[0] + 1
        doc.recompute()
        check_solid(box.Shape, (DIMS[0] + 1, *DIMS[1:]))

    export_model(folder, build, stem="demo-box", document="DemoBox",
                 deflection=0.1, angle=0.35, tolerance=1e-6, edit_check=edit_check)


def main():
    parser = argparse.ArgumentParser(description="Générer et vérifier des exports FreeCAD.")
    parser.add_argument("output", type=Path, help="Nouveau dossier de sortie (doit être absent)")
    parser.add_argument("--request", type=Path, help="Demande JSON ; par défaut, génère la boîte de démonstration")
    parser.add_argument("--script", type=Path, help="Source CAO en syntaxe Python restreinte")
    parser.add_argument("--diagnostic", type=Path)
    args = parser.parse_args()
    if args.script and args.request:
        parser.error("Choisir --script ou --request, pas les deux.")
    try:
        if args.script:
            from .cad_script import MAX_SOURCE_BYTES, generate as generate_script, parse

            with args.script.open("rb") as file:
                steps = parse(file.read(MAX_SOURCE_BYTES + 1).decode("utf-8"))
            publish_exports(args.output, lambda folder: generate_script(folder, steps))
        elif args.request is None:
            publish_exports(args.output, generate)
        else:
            from functools import partial

            from .generate_model import generate as generate_model
            from .parameters import load_request

            publish_exports(args.output, partial(generate_model, request=load_request(args.request)))
    except BuildError as exc:
        if args.diagnostic:
            args.diagnostic.write_text(json.dumps(exc.details, ensure_ascii=False), encoding="utf-8")
        parser.error(str(exc))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


def publish_exports(output, build):
    output = output.absolute()
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"Le dossier de sortie existe déjà : {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".freecad-", dir=output.parent))
    try:
        build(staging)
        if output.exists() or output.is_symlink():
            raise FileExistsError(f"Le dossier de sortie existe déjà : {output}")
        staging.rename(output)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    print(f"FCStd, STEP et STL vérifiés dans {output}")

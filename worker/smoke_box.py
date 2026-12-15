"""Generate and verify a parametric FreeCAD box using a FreeCAD-enabled Python."""

import argparse
import math
from pathlib import Path
import shutil
import tempfile


DIMS = (20, 15, 10)


def check_bounds(bounds, dims, tolerance=1e-6, origin=(0, 0, 0)):
    actual = (bounds.XMin, bounds.YMin, bounds.ZMin, bounds.XLength, bounds.YLength, bounds.ZLength)
    expected = (*origin, *dims)
    if not all(math.isclose(a, b, abs_tol=tolerance) for a, b in zip(actual, expected)):
        raise RuntimeError(f"Dimensions inattendues : {actual}, attendu : {expected}")


def check_solid(shape, dims, volume=None, origin=(0, 0, 0)):
    if shape.isNull() or not shape.isValid() or len(shape.Solids) != 1:
        raise RuntimeError("Un solide valide est attendu")
    check_bounds(shape.BoundBox, dims, origin=origin)
    if volume is None:
        volume = math.prod(dims)
    if not math.isclose(shape.Volume, volume, rel_tol=1e-8):
        raise RuntimeError(f"Volume inattendu : {shape.Volume}")


def generate(folder):
    import FreeCAD as app
    import Mesh
    import MeshPart
    import Part

    fcstd = str(folder / "demo-box.FCStd")
    step = str(folder / "demo-box.step")
    stl = str(folder / "demo-box.stl")

    doc = app.newDocument("DemoBox")
    try:
        box = doc.addObject("Part::Box", "Box")
        box.Length, box.Width, box.Height = DIMS
        doc.recompute()
        check_solid(box.Shape, DIMS)
        doc.saveAs(fcstd)
        box.Shape.exportStep(step)
        mesh = MeshPart.meshFromShape(
            Shape=box.Shape, LinearDeflection=0.1, AngularDeflection=0.35, Relative=False
        )
        mesh.write(stl)
    finally:
        app.closeDocument(doc.Name)

    doc = app.openDocument(fcstd)
    try:
        box = doc.getObject("Box")
        check_solid(box.Shape, DIMS)
        box.Length = DIMS[0] + 1
        doc.recompute()
        check_solid(box.Shape, (DIMS[0] + 1, *DIMS[1:]))
        # Leave the original FCStd unchanged so that all three files describe the same box.
    finally:
        app.closeDocument(doc.Name)

    shape = Part.Shape()
    shape.read(step)
    check_solid(shape, DIMS)
    mesh = Mesh.Mesh(stl)
    if not mesh.CountFacets or not mesh.isSolid():
        raise RuntimeError("Le fichier STL ne contient pas de maillage fermé")
    check_bounds(mesh.BoundBox, DIMS)
    print("FreeCAD", ".".join(app.Version()[:3]))


def main():
    parser = argparse.ArgumentParser(description="Générer et vérifier des exports FreeCAD.")
    parser.add_argument("output", type=Path, help="Nouveau dossier de sortie (doit être absent)")
    parser.add_argument("--request", type=Path, help="Demande JSON ; par défaut, génère la boîte de démonstration")
    parser.add_argument("--script", type=Path, help="Source CAO en syntaxe Python restreinte")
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

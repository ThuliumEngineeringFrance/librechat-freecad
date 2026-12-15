"""Generate and verify a parametric FreeCAD box using a FreeCAD-enabled Python."""

import argparse
import math
from pathlib import Path
import shutil
import tempfile


DIMS = (20, 15, 10)


def check_bounds(bounds, dims):
    actual = (bounds.XMin, bounds.YMin, bounds.ZMin, bounds.XLength, bounds.YLength, bounds.ZLength)
    expected = (0, 0, 0, *dims)
    if not all(math.isclose(a, b, abs_tol=1e-6) for a, b in zip(actual, expected)):
        raise RuntimeError(f"Dimensions inattendues : {actual}, attendu : {expected}")


def check_solid(shape, dims):
    if shape.isNull() or not shape.isValid() or len(shape.Solids) != 1:
        raise RuntimeError("Un solide valide est attendu")
    check_bounds(shape.BoundBox, dims)
    if not math.isclose(shape.Volume, math.prod(dims), rel_tol=1e-8):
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
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="Nouveau dossier de sortie (doit être absent)")
    args = parser.parse_args()
    output = args.output.absolute()
    if output.exists() or output.is_symlink():
        parser.error(f"Le dossier de sortie existe déjà : {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".demo-", dir=output.parent))
    try:
        generate(staging)
        staging.rename(output)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    print(f"FCStd, STEP et STL vérifiés dans {output}")

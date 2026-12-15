"""Generate a validated parametric model using a FreeCAD-enabled Python."""

import math

from .smoke_box import check_bounds, check_solid


STL_DEFLECTION_MM = 0.02


def add_model(doc, request, vector):
    dims = request.dimensions_mm
    if request.shape == "box":
        box = doc.addObject("Part::Box", "Box")
        box.Length, box.Width, box.Height = dims
        return box, dims, math.prod(dims)

    if request.shape == "cylinder":
        diameter, height = dims
        cylinder = doc.addObject("Part::Cylinder", "Cylinder")
        cylinder.Radius = diameter / 2
        cylinder.Height = height
        cylinder.Placement.Base = vector(diameter / 2, diameter / 2, 0)
        cylinder.setExpression("Placement.Base.x", "Radius")
        cylinder.setExpression("Placement.Base.y", "Radius")
        return cylinder, (diameter, diameter, height), math.pi * (diameter / 2) ** 2 * height

    length, width, thickness, diameter, offset_x, offset_y = dims
    blank = doc.addObject("Part::Box", "Blank")
    blank.Length, blank.Width, blank.Height = length, width, thickness
    for name, value in (("HoleDiameter", diameter), ("OffsetX", offset_x), ("OffsetY", offset_y)):
        blank.addProperty("App::PropertyLength", name, "Perçages")
        setattr(blank, name, value)

    result = blank
    positions = (
        ("Blank.OffsetX", "Blank.OffsetY"),
        ("Blank.Length - Blank.OffsetX", "Blank.OffsetY"),
        ("Blank.OffsetX", "Blank.Width - Blank.OffsetY"),
        ("Blank.Length - Blank.OffsetX", "Blank.Width - Blank.OffsetY"),
    )
    for i, (x, y) in enumerate(positions, 1):
        hole = doc.addObject("Part::Cylinder", f"Hole{i}")
        hole.setExpression("Radius", "Blank.HoleDiameter / 2")
        hole.setExpression("Height", "Blank.Height + 2 mm")
        hole.Placement.Base = vector(0, 0, -1)
        hole.setExpression("Placement.Base.x", x)
        hole.setExpression("Placement.Base.y", y)
        cut = doc.addObject("Part::Cut", f"Cut{i}" if i < len(positions) else "Plate")
        cut.Base, cut.Tool = result, hole
        result.Visibility, hole.Visibility = False, False
        result = cut
    volume = (length * width - 4 * math.pi * (diameter / 2) ** 2) * thickness
    return result, (length, width, thickness), volume


def generate(folder, request, *, builder=None):
    import FreeCAD as app
    import Mesh
    import MeshPart
    import Part

    fcstd, step, stl = (str(folder / f"model.{ext}") for ext in ("FCStd", "step", "stl"))
    doc = app.newDocument("GeneratedModel")
    try:
        if builder is None:
            model, bounds, volume = add_model(doc, request, app.Vector)
            origin = (0, 0, 0)
        else:
            model, bounds, volume, origin = builder(doc)
        name = model.Name
        doc.recompute()
        check_solid(model.Shape, bounds, volume, origin)
        doc.saveAs(fcstd)
        model.Shape.exportStep(step)
        MeshPart.meshFromShape(
            Shape=model.Shape, LinearDeflection=STL_DEFLECTION_MM, AngularDeflection=0.2, Relative=False
        ).write(stl)
    finally:
        app.closeDocument(doc.Name)

    doc = app.openDocument(fcstd)
    try:
        check_solid(doc.getObject(name).Shape, bounds, volume, origin)
    finally:
        app.closeDocument(doc.Name)

    shape = Part.Shape()
    shape.read(step)
    check_solid(shape, bounds, volume, origin)
    mesh = Mesh.Mesh(stl)
    if not mesh.CountFacets or not mesh.isSolid():
        raise RuntimeError("Le fichier STL ne contient pas de maillage fermé")
    check_bounds(mesh.BoundBox, bounds, tolerance=2 * STL_DEFLECTION_MM, origin=origin)
    print("FreeCAD", ".".join(app.Version()[:3]))

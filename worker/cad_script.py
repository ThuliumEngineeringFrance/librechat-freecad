"""Interpret a small Python-syntax CAD language without executing Python source."""

import ast


MAX_SOURCE_BYTES = 3000
SOURCE_NAME = "model.py"
OPERATIONS = {"box": 3, "cylinder": 2, "prism": 3, "move": 4, "cut": 2, "fuse": 2}


class ParseError(ValueError):
    def __init__(self, message, line=None):
        super().__init__(message)
        self.line = line


class Steps(dict):
    def __init__(self):
        super().__init__()
        self.lines = {}


def parse(source):
    if not isinstance(source, str) or len(source.encode("utf-8")) > MAX_SOURCE_BYTES:
        raise ParseError("Script attendu (3 000 octets maximum).")
    try:
        tree = ast.parse(source)
    except (SyntaxError, RecursionError) as exc:
        raise ParseError("Syntaxe de script CAO invalide.", getattr(exc, "lineno", None)) from exc
    if len(tree.body) > 16 or sum(1 for _ in ast.walk(tree)) > 512:
        raise ParseError("Script trop complexe.", tree.body[16].lineno if len(tree.body) > 16 else None)
    steps = Steps()

    def number(node, positive=False):
        sign = 1
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            sign, node = -1, node.operand
        if not isinstance(node, ast.Constant) or type(node.value) not in (int, float):
            raise ParseError("Nombre littéral attendu.", node.lineno)
        value = sign * node.value
        if not (-1000 <= value <= 1000) or (positive and value < 0.1):
            raise ParseError("Valeurs en mm : ±1 000 maximum, dimensions positives de 0,1 minimum.", node.lineno)
        return float(value)

    def shape(node):
        if not isinstance(node, ast.Name) or node.id not in steps:
            raise ParseError("Référence attendue à une forme déjà définie.", node.lineno)
        return node.id

    for statement in tree.body:
        if not (isinstance(statement, ast.Assign) and len(statement.targets) == 1
                and isinstance(statement.targets[0], ast.Name) and isinstance(statement.value, ast.Call)):
            raise ParseError("Seules les affectations de la forme nom = opération(...) sont autorisées.", statement.lineno)
        name, call = statement.targets[0].id, statement.value
        if name in steps or name in OPERATIONS:
            raise ParseError("Chaque nom de forme doit être unique et distinct des opérations.", statement.lineno)
        op = call.func.id if isinstance(call.func, ast.Name) else None
        args = call.args
        if op not in OPERATIONS or call.keywords or len(args) != OPERATIONS[op]:
            raise ParseError("Opération CAO inconnue ou arguments incorrects.", call.lineno)
        if op in {"box", "cylinder"}:
            values = tuple(number(arg, positive=True) for arg in args)
        elif op == "prism":
            plane, outline, length = args
            if not isinstance(plane, ast.Constant) or plane.value not in ("xy", "xz", "yz"):
                raise ParseError("Plan attendu : 'xy', 'xz' ou 'yz'.", plane.lineno)
            if not isinstance(outline, (ast.List, ast.Tuple)) or not 3 <= len(outline.elts) <= 24:
                raise ParseError("Un profil doit contenir entre 3 et 24 points.", outline.lineno)
            points = []
            for point in outline.elts:
                if not isinstance(point, (ast.List, ast.Tuple)) or len(point.elts) != 2:
                    raise ParseError("Chaque point du profil doit avoir deux coordonnées.", point.lineno)
                points.append(tuple(number(coord) for coord in point.elts))
            if len(set(points)) != len(points):
                raise ParseError("Points du profil distincts attendus ; la fermeture est automatique.", outline.lineno)
            values = (plane.value, points, number(length, positive=True))
        elif op == "move":
            values = (shape(args[0]), *(number(arg) for arg in args[1:]))
        else:
            values = tuple(shape(arg) for arg in args)
        steps.lines[name] = statement.lineno
        steps[name] = (op, values)
    if not steps or next(reversed(steps)) != "result":
        raise ParseError("La dernière affectation doit porter le nom result.", tree.body[-1].lineno if tree.body else None)
    return steps


def generate(folder, steps):
    from .errors import BuildError
    from .generate_model import generate
    from .smoke_box import build_stage, validate_solid

    def build(doc):
        import FreeCAD as app
        import Part

        vector = app.Vector
        shapes = {}
        for name, (op, args) in steps.items():
            line = steps.lines[name]
            with build_stage("OPERATION", line, op):
                if op == "box":
                    solid = Part.makeBox(*args)
                elif op == "cylinder":
                    solid = Part.makeCylinder(args[0] / 2, args[1])
                elif op == "prism":
                    plane, points, length = args
                    if plane == "xy":
                        vertices, direction = [vector(a, b, 0) for a, b in points], vector(0, 0, length)
                    elif plane == "xz":
                        vertices, direction = [vector(a, 0, b) for a, b in points], vector(0, length, 0)
                    else:
                        vertices, direction = [vector(0, a, b) for a, b in points], vector(length, 0, 0)
                    solid = Part.Face(Part.makePolygon([*vertices, vertices[0]])).extrude(direction)
                elif op == "move":
                    solid = shapes[args[0]].copy()
                    solid.translate(vector(*args[1:]))
                else:
                    left, right = (shapes[arg] for arg in args)
                    solid = (left.cut(right) if op == "cut" else left.fuse(right)).removeSplitter()
                validate_solid(solid, line, op)
                bounds = solid.BoundBox
                coordinates = (bounds.XMin, bounds.YMin, bounds.ZMin, bounds.XMax, bounds.YMax, bounds.ZMax)
                if not all(-1000 <= coord <= 1000 for coord in coordinates):
                    raise BuildError("BOUNDS", line, op)
            shapes[name] = solid
        obj = doc.addObject("Part::Feature", "Result")
        obj.Shape = shapes["result"]
        bounds = obj.Shape.BoundBox
        return (obj, (bounds.XLength, bounds.YLength, bounds.ZLength), obj.Shape.Volume,
                (bounds.XMin, bounds.YMin, bounds.ZMin))

    generate(folder, None, builder=build)

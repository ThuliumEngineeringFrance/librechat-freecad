import unittest

from worker.cad_script import parse


class CadScriptTest(unittest.TestCase):
    def test_approved_operations(self):
        steps = parse("base = box(10, 10, 10)\npin = cylinder(2, 10)\n"
                      "hole = move(pin, 5, 5, 0)\nresult = cut(base, hole)\n")
        self.assertEqual(steps["hole"], ("move", ("pin", 5, 5, 0)))
        self.assertEqual(steps["result"], ("cut", ("base", "hole")))

    def test_source_lines_and_safe_errors(self):
        steps = parse("# header\n\nresult = box(1, 2, 3)")
        self.assertEqual(steps.lines["result"], 3)
        for source, line in (("\nresult = (", 2), ("\nprivate = box(1,2,3)", 2),
                             ("result = box(1,\nprivate, 3)", 2), ("\nimport private", 2),
                             ("result = cut(\nprivate, private)", 2), ("", None)):
            with self.subTest(source=source):
                with self.assertRaises(ValueError) as caught:
                    parse(source)
                self.assertEqual(caught.exception.line, line)
                self.assertNotIn("private", str(caught.exception))

    def test_rejects_unsupported_syntax(self):
        for source in (
            "import FreeCAD\nresult = box(1, 1, 1)",
            "result = Part.makeBox(1, 1, 1)", "result = open('test')",
            "result = box(1+1, 1, 1)", "result = box(1e999, 1, 1)",
            "result = box(True, 1, 1)", "result = box(0, 1, 1)",
            "result = cut(missing, missing)", "result = box(*[1, 1, 1])",
            "result = prism('xz', [(0,0),(1,0),(0,0)], 1)", "#" * 3001,
        ):
            with self.subTest(source=source), self.assertRaises(ValueError):
                parse(source)

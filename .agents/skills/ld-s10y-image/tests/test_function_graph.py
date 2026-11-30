"""函数曲线：`functionGraph` 这个 object 和 `pointOnCurve` 这条断言。

为什么有这一条：STEMROBIN-195 之前，`objects` 里没有函数曲线，双曲线和抛物线
只能走 `svgPath`，而 `svgPath` 要的是原扫描图的屏幕路径坐标；同时质量闸要求
`source.inventory` 对着原始扫描像素建立。于是「用图象解方程」这类课无路可走——
要么不做，要么在唯一用来保证诚实的地方声明一次并未做过的源像素推导。
7a 的 alg7-c1-s3-n10 就是这样卡死在 cap4 的。

曲线的形状由课文里印着的那个方程决定，所以它走表达式；而既然走表达式，
断言就必须**真的把它算出来**，否则 `pointOnCurve` 和「我说它过这个点」没有区别。
"""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
MODULE_SPEC = importlib.util.spec_from_file_location(
    "validate_spec", SKILL / "scripts" / "validate_spec.py",
)
MODULE = importlib.util.module_from_spec(MODULE_SPEC)
MODULE_SPEC.loader.exec_module(MODULE)


def spec(point=(2, 4), expression="8/x", domain=(1.4, 6)):
    return {
        "schema": "ld-s10y-image/figure-spec@2",
        "id": "fig-curve-test",
        "mode": "deterministic",
        "description": "Graphical solution: y = 8/x meets y = x.",
        "source": {
            "image": {"path": "x.png", "sha256": "0" * 64},
            "authoritativeText": [{"text": "Solve 8/x = x by drawing both graphs."}],
            "inventory": [
                {"id": "hyperbola", "description": "Curve from the printed equation.",
                 "objects": ["hyperbola"], "assertions": ["a1"]},
                {"id": "markA", "description": "Marked point A.", "objects": ["A"]},
            ],
        },
        "canvas": {"width": 420, "height": 340,
                   "boundingBox": [-6, 6, 6, -6], "background": "paper"},
        "display": {"layout": "inline", "maxWidthPx": 420,
                    "minTextPx": 16, "widths": [331, 420]},
        "objects": [
            {"id": "hyperbola", "type": "functionGraph",
             "expression": expression, "domain": list(domain), "stroke": "accent"},
            {"id": "A", "type": "point", "at": list(point), "label": "A"},
        ],
        "assertions": [
            {"id": "a1", "type": "pointOnCurve", "point": "A", "curve": "hyperbola"},
        ],
    }


def errors_for(document):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "spec.json"
        path.write_text(json.dumps(document), encoding="utf-8")
        return MODULE.geometry_errors(document, f"{path}")


class ExpressionWhitelistTests(unittest.TestCase):
    """表达式最终要被编译执行，白名单是它唯一的闸。"""

    def test_ordinary_algebra_is_allowed(self):
        for expression in ("8/x", "x^2 - 2*x", "sqrt(x)", "abs(x) + pi"):
            self.assertTrue(
                MODULE.expression_is_safe(expression), expression,
            )

    def test_anything_that_is_not_arithmetic_is_rejected(self):
        for expression in (
            "__import__('os').system('ls')",
            "open('/etc/passwd').read()",
            "x.__class__",
            "lambda: 1",
        ):
            self.assertFalse(
                MODULE.expression_is_safe(expression), expression,
            )


class EvaluateCurveTests(unittest.TestCase):
    def test_it_actually_computes(self):
        self.assertAlmostEqual(MODULE.evaluate_curve("8/x", 2), 4.0)
        self.assertAlmostEqual(MODULE.evaluate_curve("x^2 - 2*x", 3), 3.0)

    def test_undefined_points_do_not_raise(self):
        """x=0 上的 8/x 要返回 None，不能把校验器崩掉。"""
        self.assertIsNone(MODULE.evaluate_curve("8/x", 0))

    def test_a_rejected_expression_never_evaluates(self):
        self.assertIsNone(MODULE.evaluate_curve("__import__('os')", 1))


class PointOnCurveTests(unittest.TestCase):
    """这条断言必须被**算出来**，不然它只是作者的一句声明。"""

    def assertions_of(self, document):
        return MODULE.assertion_errors(
            document["assertions"], document["objects"],
            {"A": tuple(document["objects"][1]["at"])},
        )

    def test_a_point_on_the_curve_passes(self):
        self.assertEqual(self.assertions_of(spec(point=(2, 4))), [])

    def test_a_point_off_the_curve_is_caught(self):
        errors = self.assertions_of(spec(point=(2, 3)))
        self.assertTrue(errors)
        self.assertIn("gives y=4", errors[0])

    def test_a_point_outside_the_domain_is_caught(self):
        errors = self.assertions_of(spec(point=(0.5, 16), domain=(1.4, 6)))
        self.assertTrue(errors)
        self.assertIn("domain", errors[0])

    def test_the_curve_reference_must_be_a_function_graph(self):
        document = spec()
        document["assertions"][0]["curve"] = "A"
        errors = self.assertions_of(document)
        self.assertTrue(errors)
        self.assertIn("functionGraph", errors[0])


class GeometryTests(unittest.TestCase):
    def test_function_graph_is_a_known_type(self):
        self.assertIn("functionGraph", MODULE.GEOMETRY_TYPES)

    def test_domain_must_be_ordered(self):
        errors = MODULE.function_graph_errors(
            {"type": "functionGraph", "expression": "x", "domain": [6, 1]},
            "objects[0]",
        )
        self.assertTrue(any("xMin < xMax" in e for e in errors))

    def test_expression_is_required(self):
        errors = MODULE.function_graph_errors(
            {"type": "functionGraph", "domain": [0, 1]}, "objects[0]",
        )
        self.assertTrue(any("expression" in e for e in errors))


if __name__ == "__main__":
    unittest.main()

"""An effect's expressions (fx/expr.py): what GLSL they become, and that
nothing outside the list gets through."""
from __future__ import annotations

import pytest

from video_as_code.fx.expr import ExprError, compile_expr

NAMES = ("p", "width", "softness")


@pytest.mark.parametrize("source, glsl", [
    (3, "3.0"),
    (0.25, "0.25"),
    (-2, "-2.0"),
    ("-width * ease.in_out_cubic(p)", "((-width) * ease_in_out_cubic(p))"),
    ("p % 2", "mod(p, 2.0)"),
    ("noise(p, 1) / 2 + softness", "((fx_noise(vec2(p, 1.0), 0.0) / 2.0) + softness)"),
    ("clamp(mix(0, width, p), 0, smoothstep(0, 1, p))", "clamp(mix(0.0, width, p), 0.0, smoothstep(0.0, 1.0, p))"),
    ("1e-5", "1e-05"),
])
def test_glsl(source, glsl):
    assert compile_expr(source, NAMES) == glsl


@pytest.mark.parametrize("name", [f"{kind}_{curve}" for kind in ("in", "out", "in_out")
                                  for curve in ("sine", "quad", "cubic", "expo")])
def test_every_easing(name):
    assert compile_expr(f"ease.{name}(p)", NAMES) == f"ease_{name}(p)"


@pytest.mark.parametrize("bad", [
    "__import__('os')", "p.real", "p ** 2", "p if p else 1", "p < 1", "[p]", "'a'", "True", True, "open(1)",
    "ease.bounce(p)", "ease(p)", "q + 1", "min(p)", "min(p, p, p)", "mix(a=p, b=p, c=p)", "sin(*p)", "p +", "", "1e999",
    float("nan"), None, [1], "p\0", "-" * 5000 + "p",
])
def test_rejected(bad):
    with pytest.raises(ExprError):
        compile_expr(bad, NAMES)


def test_the_error_names_what_is_wrong():
    with pytest.raises(ExprError, match="heigth"):
        compile_expr("heigth / 2", NAMES)


@pytest.mark.parametrize("source", ["- -1", "-(-1)", "-(-(-2))", "1 - -1"])
def test_two_minuses_never_make_a_decrement(source):
    assert "--" not in compile_expr(source, ())

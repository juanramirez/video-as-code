"""An effect's expressions, as GLSL: arithmetic, a fixed list of functions and
the names the caller allows. Parsed with `ast`, never executed."""
from __future__ import annotations

import ast
import math
from typing import Collection, Mapping

from ..i18n import msg

EASINGS = tuple(f"{kind}_{curve}" for kind in ("in", "out", "in_out") for curve in ("sine", "quad", "cubic", "expo"))
# name -> how many arguments
FUNCTIONS = {"min": 2, "max": 2, "abs": 1, "clamp": 3, "mix": 3, "smoothstep": 3, "sin": 1, "cos": 1, "sqrt": 1,
             "pow": 2, "floor": 1, "noise": 2}
_OPERATORS = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/"}
_MAX_LENGTH = 500


class ExprError(ValueError):
    pass


def _number(value: object) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ExprError(msg("validation.fx_expr_number", value=value))
    return repr(float(value))


def _function(node: ast.Call) -> tuple[str, int]:
    """The GLSL name and the argument count of what `node` calls."""
    func = node.func
    if isinstance(func, ast.Name) and func.id in FUNCTIONS:
        return func.id, FUNCTIONS[func.id]
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id == "ease":
        if func.attr in EASINGS:
            return f"ease_{func.attr}", 1
        raise ExprError(msg("validation.fx_expr_function", name=f"ease.{func.attr}"))
    raise ExprError(msg("validation.fx_expr_function", name=func.id if isinstance(func, ast.Name) else type(func).__name__))


def _emit(node: ast.AST, names: Collection[str]) -> str:
    if isinstance(node, ast.Constant):
        return _number(node.value)
    if isinstance(node, ast.Name):
        if node.id not in names:
            raise ExprError(msg("validation.fx_expr_name", name=node.id))
        return names[node.id] if isinstance(names, Mapping) else node.id
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        if isinstance(node.operand, ast.Constant):
            # in brackets: after another minus it would read `--`, GLSL's decrement
            return f"(-{_number(node.operand.value)})"
        return f"(-{_emit(node.operand, names)})"
    if isinstance(node, ast.BinOp):
        left, right = _emit(node.left, names), _emit(node.right, names)
        if isinstance(node.op, ast.Mod):
            return f"mod({left}, {right})"
        if type(node.op) in _OPERATORS:
            return f"({left} {_OPERATORS[type(node.op)]} {right})"
    if isinstance(node, ast.Call) and not node.keywords:
        name, count = _function(node)
        if len(node.args) != count:
            raise ExprError(msg("validation.fx_expr_arguments", name=name, count=count, given=len(node.args)))
        args = [_emit(arg, names) for arg in node.args]
        if name == "noise":
            return f"fx_noise(vec2({args[0]}, {args[1]}), 0.0)"
        return f"{name}({', '.join(args)})"
    raise ExprError(msg("validation.fx_expr_not_allowed", what=type(node).__name__))


def compile_expr(source: object, names: Collection[str]) -> str:
    """`source` (a number, or an expression as text) as a GLSL float. `names`
    are the ones it may use; a mapping gives what each is written as."""
    if not isinstance(source, str):
        return _number(source)
    if len(source) > _MAX_LENGTH:
        raise ExprError(msg("validation.fx_expr_long", limit=_MAX_LENGTH))
    try:
        tree = ast.parse(source.strip(), mode="eval")
    except (SyntaxError, ValueError, RecursionError, MemoryError) as exc:
        raise ExprError(msg("validation.fx_expr_syntax", source=source)) from exc
    return _emit(tree.body, names)

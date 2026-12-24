# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Example skill: safe arithmetic evaluation (never uses eval())."""

import ast
import operator

# Allowed binary/unary operators only.
_ALLOWED_BINOPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_ALLOWED_UNARYOPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


def _evaluate(node):
    """Recursively evaluate an AST node; only numbers and basic arithmetic."""
    if isinstance(node, ast.Expression):
        return _evaluate(node.body)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return node.value
        raise ValueError(f"unsupported value: {node.value!r}")
    if isinstance(node, ast.BinOp):
        op_type = type(node.op)
        if op_type not in _ALLOWED_BINOPS:
            raise ValueError(f"unsupported operator: {op_type.__name__}")
        return _ALLOWED_BINOPS[op_type](_evaluate(node.left), _evaluate(node.right))
    if isinstance(node, ast.UnaryOp):
        op_type = type(node.op)
        if op_type not in _ALLOWED_UNARYOPS:
            raise ValueError(f"unsupported operator: {op_type.__name__}")
        return _ALLOWED_UNARYOPS[op_type](_evaluate(node.operand))
    raise ValueError(f"unsupported expression element: {type(node).__name__}")


def _run(args: dict) -> str:
    if not isinstance(args, dict):
        return "Error: args must be a dict with an 'expression' key."
    expr = args.get("expression")
    if not isinstance(expr, str) or not expr.strip():
        return "Error: provide an 'expression' string to evaluate."
    try:
        tree = ast.parse(expr, mode="eval")
        result = _evaluate(tree)
    except SyntaxError as exc:
        return f"Error: invalid expression syntax ({exc})."
    except ZeroDivisionError:
        return "Error: division by zero."
    except ValueError as exc:
        return f"Error: {exc} Only numbers and + - * / // % ** with parentheses are allowed."
    except Exception as exc:  # pragma: no cover - defensive
        return f"Error: could not evaluate expression ({exc})."
    # Pretty-print: drop trailing .0 for whole-number floats.
    if isinstance(result, float) and result.is_integer():
        return str(int(result))
    return str(result)


def register() -> dict:
    return {
        "name": "calculate",
        "description": "Safely evaluate a basic arithmetic expression.",
        "args": {"expression": "e.g. (12+8)/4"},
        "run": _run,
    }


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'calculator',
    'description': 'Safely evaluate a basic arithmetic expression.',
    'color': '#65A30D',
    'emoji': '🧮',
    'vibe': 'helpful, direct, plain-English',
    "services": ['expression'],
}

from __future__ import annotations

import ast
import math
import re
from typing import Any, Mapping

COL_PLACEHOLDER_RE = re.compile(r"\{([^{}]*)\}")
IDENT_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,62}$")
COL_PREFIX = "__col__"

ALLOWED_FUNCS = {"MIN", "MAX", "ABS", "ROUND", "SQRT"}


class FormulaError(ValueError):
    """Base error for invalid user formulas."""


class FormulaSyntaxError(FormulaError):
    """Syntax or disallowed construct in formula."""


class FormulaCycleError(FormulaError):
    """Circular dependency between formula columns."""


def _preprocess_formula(expr: str) -> tuple[str, list[str]]:
    if not expr or not expr.strip():
        raise FormulaSyntaxError("Пустая формула")
    cleaned = expr.strip()
    if cleaned.startswith("="):
        cleaned = cleaned[1:].strip()
    if not cleaned:
        raise FormulaSyntaxError("Пустая формула после знака '='")
    if len(cleaned) > 500:
        raise FormulaSyntaxError("Формула слишком длинная (максимум 500 символов)")

    deps: list[str] = []

    def _replace_match(match: re.Match[str]) -> str:
        raw_key = match.group(1).strip()
        if not IDENT_RE.match(raw_key):
            raise FormulaSyntaxError(f"Некорректная ссылка на столбец '{{{raw_key}}}'")
        if raw_key not in deps:
            deps.append(raw_key)
        return f"{COL_PREFIX}{raw_key}"

    substituted = COL_PLACEHOLDER_RE.sub(_replace_match, cleaned)
    if "{" in substituted or "}" in substituted:
        raise FormulaSyntaxError("Непарные фигурные скобки '{' или '}' в формуле")

    # Convert Excel-style '^' exponentiation to Python '**' for true mathematical precedence
    substituted = substituted.replace("^", "**")

    return substituted, deps


def _validate_ast_node(node: ast.AST) -> None:
    if isinstance(node, ast.Expression):
        _validate_ast_node(node.body)
        return

    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise FormulaSyntaxError("В формулах разрешены только числовые константы")
        if not math.isfinite(float(node.value)):
            raise FormulaSyntaxError("Числовая константа вне допустимого диапазона")
        return

    if isinstance(node, ast.Name):
        if not node.id.startswith(COL_PREFIX):
            raise FormulaSyntaxError(
                f"Неизвестный идентификатор '{node.id}'. Ссылки на столбцы пишите в фигурных скобках: {{{node.id}}}"
            )
        return

    if isinstance(node, ast.UnaryOp):
        if not isinstance(node.op, (ast.UAdd, ast.USub)):
            raise FormulaSyntaxError("Разрешены только унарные операторы '+' и '-'")
        _validate_ast_node(node.operand)
        return

    if isinstance(node, ast.BinOp):
        if not isinstance(
            node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow, ast.BitXor)
        ):
            raise FormulaSyntaxError(
                "Разрешены только арифметические операторы +, -, *, /, ^"
            )
        _validate_ast_node(node.left)
        _validate_ast_node(node.right)
        return

    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise FormulaSyntaxError("Некорректный вызов функции")
        fn_name = node.func.id.upper()
        if fn_name not in ALLOWED_FUNCS:
            raise FormulaSyntaxError(
                f"Функция '{node.func.id}' не поддерживается. Доступны: {', '.join(sorted(ALLOWED_FUNCS))}"
            )
        if node.keywords:
            raise FormulaSyntaxError("Именованные аргументы в функциях не поддерживаются")
        argc = len(node.args)
        if fn_name in ("ABS", "SQRT") and argc != 1:
            raise FormulaSyntaxError(f"Функция {fn_name} принимает ровно 1 аргумент")
        if fn_name == "ROUND" and argc not in (1, 2):
            raise FormulaSyntaxError("Функция ROUND принимает 1 или 2 аргумента")
        if fn_name in ("MIN", "MAX") and argc < 1:
            raise FormulaSyntaxError(f"Функция {fn_name} требует хотя бы 1 аргумент")
        for arg in node.args:
            _validate_ast_node(arg)
        return

    raise FormulaSyntaxError("Недопустимая конструкция в формуле")


def parse_formula(expr: str) -> tuple[ast.Expression, list[str]]:
    substituted, deps = _preprocess_formula(expr)
    try:
        tree = ast.parse(substituted, mode="eval")
    except SyntaxError as exc:
        raise FormulaSyntaxError(f"Синтаксическая ошибка в формуле: {expr}") from exc
    _validate_ast_node(tree)
    return tree, deps


def extract_dependencies(expr: str | None) -> list[str]:
    if not expr or not expr.strip():
        return []
    _, deps = parse_formula(expr)
    return deps


def validate_and_sort_columns(columns: list[Mapping[str, Any]]) -> list[str]:
    """
    Validates all formula columns against available numeric/formula columns (+ built-in 'trl'),
    checks for circular references, and returns topological order of formula column keys.
    """
    col_types: dict[str, str] = {"trl": "number"}
    for col in columns:
        col_types[str(col["key"])] = str(col["data_type"])

    formula_deps: dict[str, list[str]] = {}
    for col in columns:
        key = str(col["key"])
        dtype = str(col["data_type"])
        if dtype == "formula":
            expr = col.get("formula_expr")
            _, deps = parse_formula(expr or "")
            for dep in deps:
                if dep not in col_types:
                    raise FormulaSyntaxError(
                        f"Столбец '{col.get('label', key)}' ссылается на несуществующий столбец '{{{dep}}}'"
                    )
                if col_types[dep] == "text":
                    raise FormulaSyntaxError(
                        f"Столбец '{col.get('label', key)}' ссылается на текстовый столбец '{{{dep}}}'"
                    )
            formula_deps[key] = deps

    # DFS cycle detection + post-order topological sort
    state: dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=done
    stack: list[str] = []
    topo_order: list[str] = []

    def dfs(node: str) -> None:
        state[node] = 1
        stack.append(node)
        for dep in formula_deps.get(node, []):
            if dep not in formula_deps:
                continue
            dep_state = state.get(dep, 0)
            if dep_state == 1:
                idx = stack.index(dep)
                cycle_path = " -> ".join(stack[idx:] + [dep])
                raise FormulaCycleError(f"Обнаружена циклическая ссылка в формулах: {cycle_path}")
            if dep_state == 0:
                dfs(dep)
        stack.pop()
        state[node] = 2
        topo_order.append(node)

    for f_key in formula_deps:
        if state.get(f_key, 0) == 0:
            dfs(f_key)

    return topo_order


def resolve_transitive_dependencies(
    key: str, formula_deps_map: Mapping[str, list[str]]
) -> list[str]:
    """Returns all direct and indirect dependencies of `key` preserving discovery order."""
    visited: list[str] = []

    def visit(k: str) -> None:
        for dep in formula_deps_map.get(k, []):
            if dep not in visited:
                visited.append(dep)
                visit(dep)

    visit(key)
    return visited


def _eval_node(node: ast.AST, env: Mapping[str, float]) -> float:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, env)

    if isinstance(node, ast.Constant):
        return float(node.value)  # type: ignore[arg-type]

    if isinstance(node, ast.Name):
        col_key = node.id[len(COL_PREFIX) :]
        val = env.get(col_key)
        if val is None or not math.isfinite(val):
            raise ValueError("Missing input")
        return float(val)

    if isinstance(node, ast.UnaryOp):
        v = _eval_node(node.operand, env)
        return v if isinstance(node.op, ast.UAdd) else -v

    if isinstance(node, ast.BinOp):
        left = _eval_node(node.left, env)
        right = _eval_node(node.right, env)
        if isinstance(node.op, ast.Add):
            res = left + right
        elif isinstance(node.op, ast.Sub):
            res = left - right
        elif isinstance(node.op, ast.Mult):
            res = left * right
        elif isinstance(node.op, ast.Div):
            if right == 0.0:
                raise ZeroDivisionError("Division by zero")
            res = left / right
        elif isinstance(node.op, (ast.Pow, ast.BitXor)):
            if abs(right) > 1000:
                raise OverflowError("Exponent too large")
            res = math.pow(left, right)
        else:
            raise FormulaSyntaxError("Unsupported operator")
        if not math.isfinite(res):
            raise OverflowError("Non-finite result")
        return res

    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        fn = node.func.id.upper()
        args = [_eval_node(a, env) for a in node.args]
        if fn == "MIN":
            res = min(args)
        elif fn == "MAX":
            res = max(args)
        elif fn == "ABS":
            res = abs(args[0])
        elif fn == "SQRT":
            if args[0] < 0:
                raise ValueError("Negative sqrt")
            res = math.sqrt(args[0])
        elif fn == "ROUND":
            digits = int(round(args[1])) if len(args) == 2 else 0
            res = float(round(args[0], digits))
        else:
            raise FormulaSyntaxError("Unsupported function")
        if not math.isfinite(res):
            raise OverflowError("Non-finite result")
        return res

    raise FormulaSyntaxError("Invalid AST node")


def evaluate_formula(
    parsed_tree: ast.Expression, numeric_values: Mapping[str, float | None]
) -> float | None:
    """Safely evaluates a pre-parsed formula tree. Returns None on missing data or math errors."""
    clean_env: dict[str, float] = {}
    for k, v in numeric_values.items():
        if v is not None and isinstance(v, (int, float)) and not isinstance(v, bool):
            fv = float(v)
            if math.isfinite(fv):
                clean_env[k] = fv
    try:
        res = _eval_node(parsed_tree, clean_env)
        return res if math.isfinite(res) else None
    except (ZeroDivisionError, OverflowError, ValueError, TypeError):
        return None


def _format_en_number(val: int | float) -> str:
    if isinstance(val, int) and not isinstance(val, bool):
        return str(val)
    fval = float(val)
    if fval.is_integer() and abs(fval) < 1e15:
        return str(int(fval))
    return format(fval, ".12g")


def _compile_node_to_excel(node: ast.AST, cell_map: Mapping[str, str]) -> str:
    if isinstance(node, ast.Expression):
        return _compile_node_to_excel(node.body, cell_map)

    if isinstance(node, ast.Constant):
        return _format_en_number(node.value)  # type: ignore[arg-type]

    if isinstance(node, ast.Name):
        col_key = node.id[len(COL_PREFIX) :]
        if col_key not in cell_map:
            raise KeyError(f"Missing Excel cell mapping for '{col_key}'")
        return cell_map[col_key]

    if isinstance(node, ast.UnaryOp):
        inner = _compile_node_to_excel(node.operand, cell_map)
        sign = "+" if isinstance(node.op, ast.UAdd) else "-"
        if isinstance(node.operand, (ast.BinOp, ast.UnaryOp)):
            return f"{sign}({inner})"
        return f"{sign}{inner}"

    if isinstance(node, ast.BinOp):
        left = _compile_node_to_excel(node.left, cell_map)
        right = _compile_node_to_excel(node.right, cell_map)
        if isinstance(node.op, (ast.Pow, ast.BitXor)):
            return f"POWER({left},{right})"
        op_map = {
            ast.Add: "+",
            ast.Sub: "-",
            ast.Mult: "*",
            ast.Div: "/",
        }
        op_str = op_map[type(node.op)]
        if isinstance(node.left, ast.BinOp):
            left = f"({left})"
        if isinstance(node.right, (ast.BinOp, ast.UnaryOp)):
            right = f"({right})"
        return f"{left}{op_str}{right}"

    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        fn = node.func.id.upper()
        args = [_compile_node_to_excel(a, cell_map) for a in node.args]
        if fn == "ROUND" and len(args) == 1:
            args.append("0")
        return f"{fn}({','.join(args)})"

    raise FormulaSyntaxError("Cannot compile AST node to Excel")


def compile_to_excel_formula(
    expr: str, cell_map: Mapping[str, str]
) -> str:
    """
    Compiles user formula to strict OOXML EN-US formula string wrapped in COUNT + IFERROR guards.
    Raises KeyError if any referenced column is missing from `cell_map`.
    """
    tree, deps = parse_formula(expr)
    body = _compile_node_to_excel(tree, cell_map)
    ref_cells: list[str] = []
    for d in deps:
        cell = cell_map[d]
        if cell not in ref_cells:
            ref_cells.append(cell)

    if ref_cells:
        cells_csv = ",".join(ref_cells)
        return f'=IF(COUNT({cells_csv})<{len(ref_cells)},"",IFERROR({body},""))'
    return f'=IFERROR({body},"")'

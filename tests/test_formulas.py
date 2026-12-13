from __future__ import annotations

import pytest

from app.engine.formulas import (
    FormulaCycleError,
    FormulaSyntaxError,
    compile_to_excel_formula,
    evaluate_formula,
    parse_formula,
    validate_and_sort_columns,
)


def test_parse_and_evaluate_valid_formulas() -> None:
    tree, deps = parse_formula("=ROUND({price} / {weight}, 3)")
    assert deps == ["price", "weight"]
    val = evaluate_formula(tree, {"price": 500.0, "weight": 200.0})
    assert val == pytest.approx(2.5)

    tree2, deps2 = parse_formula("{power_w}*24*365/1000 + MIN({a}, {b}) + SQRT({c}) + {d}^2")
    assert deps2 == ["power_w", "a", "b", "c", "d"]
    res2 = evaluate_formula(
        tree2, {"power_w": 10.0, "a": 5.0, "b": 2.0, "c": 9.0, "d": 3.0}
    )
    # 87.6 + 2 + 3 + 9 = 101.6
    assert res2 == pytest.approx(101.6)


def test_safe_handling_of_zero_division_and_missing_values() -> None:
    tree, _ = parse_formula("={price}/{weight}")
    assert evaluate_formula(tree, {"price": 100.0, "weight": 0.0}) is None
    assert evaluate_formula(tree, {"price": 100.0, "weight": None}) is None
    assert evaluate_formula(tree, {"price": 100.0}) is None

    sqrt_tree, _ = parse_formula("=SQRT({x})")
    assert evaluate_formula(sqrt_tree, {"x": -4.0}) is None


@pytest.mark.parametrize(
    "malicious_expr",
    [
        "__import__('os').system('echo pwn')",
        "open('/etc/passwd')",
        "{price}.__class__",
        "[x for x in (1, 2)]",
        "lambda x: x",
        "price / weight",  # bare identifiers without {} must be rejected
        "={price} > 10",
        "='hello'",
        "={bad-key} + 1",
        "={unclosed + 1",
        "=UNKNOWN_FN({price})",
    ],
)
def test_rejects_unsafe_or_invalid_syntax(malicious_expr: str) -> None:
    with pytest.raises(FormulaSyntaxError):
        parse_formula(malicious_expr)


def test_cycle_detection_and_topological_order() -> None:
    valid_cols = [
        {"key": "a", "label": "A", "data_type": "number"},
        {"key": "c", "label": "C", "data_type": "formula", "formula_expr": "={b}*2"},
        {"key": "b", "label": "B", "data_type": "formula", "formula_expr": "={a}+10"},
    ]
    order = validate_and_sort_columns(valid_cols)
    assert order == ["b", "c"]

    cyclic_cols = [
        {"key": "x", "label": "X", "data_type": "formula", "formula_expr": "={y}+1"},
        {"key": "y", "label": "Y", "data_type": "formula", "formula_expr": "={z}+1"},
        {"key": "z", "label": "Z", "data_type": "formula", "formula_expr": "={x}+1"},
    ]
    with pytest.raises(FormulaCycleError):
        validate_and_sort_columns(cyclic_cols)

    text_ref_cols = [
        {"key": "note", "label": "Note", "data_type": "text"},
        {"key": "f", "label": "F", "data_type": "formula", "formula_expr": "={note}*2"},
    ]
    with pytest.raises(FormulaSyntaxError):
        validate_and_sort_columns(text_ref_cols)


def test_compile_to_excel_en_us_syntax() -> None:
    excel_str = compile_to_excel_formula(
        "=ROUND({price}/{weight} + {trl}^2, 2)",
        {"price": "F5", "weight": "E5", "trl": "D5"},
    )
    assert ";" not in excel_str
    assert excel_str.startswith("=IF(COUNT(F5,E5,D5)<3,\"\",IFERROR(")
    assert "ROUND(" in excel_str
    assert "POWER(D5,2)" in excel_str

    # 1-arg ROUND in Python must compile to 2-arg ROUND(x,0) in Excel
    excel_round1 = compile_to_excel_formula("=ROUND({price}/3)", {"price": "F5"})
    assert "ROUND(F5/3,0)" in excel_round1

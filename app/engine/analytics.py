from __future__ import annotations

import ast
import math
from typing import Any

from app.engine.formulas import (
    FormulaError,
    evaluate_formula,
    extract_dependencies,
    parse_formula,
    resolve_transitive_dependencies,
    validate_and_sort_columns,
)
from app.models import RiskEntry, Study, TeoEntry


def format_num_short(val: float | int | None) -> str:
    if val is None:
        return "—"
    fval = float(val)
    if not math.isfinite(fval):
        return "—"
    if fval.is_integer() and abs(fval) < 1e15:
        return str(int(fval))
    return f"{fval:.4g}" if abs(fval) < 0.01 else f"{round(fval, 3):g}"


def compute_buffer_bounds(
    limit_op: str | None,
    limit_min: float | None,
    limit_max: float | None,
    warn_margin_pct: float,
) -> dict[str, float | None]:
    """
    Computes exact yellow buffer thresholds so Python, Frontend UI, and Excel Conditional Formatting
    use identical boundary numbers.
    """
    m = max(0.0, float(warn_margin_pct or 0.0)) / 100.0
    if limit_op == "<=" and limit_max is not None:
        width = abs(limit_max) * m
        return {"warn_low": limit_max - width, "warn_high": limit_max}
    if limit_op == ">=" and limit_min is not None:
        width = abs(limit_min) * m
        return {"warn_low": limit_min, "warn_high": limit_min + width}
    if limit_op == "between" and limit_min is not None and limit_max is not None:
        span = max(0.0, limit_max - limit_min)
        delta = min(span * m, span / 2.0)
        return {"warn_low_edge": limit_min + delta, "warn_high_edge": limit_max - delta}
    return {}


def evaluate_cell_limit(
    val: float | None,
    col: dict[str, Any],
) -> tuple[str, str | None]:
    """
    Evaluates a numeric/formula value against column limits & scoring status.
    Returns (status, reason_text) where status in {'normal', 'warning', 'violation'}.
    Soft mode for missing values: empty field does NOT trigger violation; it returns 'warning'
    if the column has a limit or participates in scoring.
    """
    label = col["label"]
    unit = (col.get("unit") or "").strip()
    unit_suffix = f" {unit}" if unit and unit != "—" else ""
    op = col.get("limit_op") or "none"
    lmin = col.get("limit_min")
    lmax = col.get("limit_max")
    margin = float(col.get("warn_margin_pct") or 0.0)
    is_scoring = bool(col.get("is_scoring"))

    if val is None or not math.isfinite(val):
        if op in ("<=", ">=", "between") or is_scoring:
            return "warning", f"{label}: нет данных"
        return "normal", None

    v_str = f"{format_num_short(val)}{unit_suffix}"

    if op == "<=" and lmax is not None:
        max_str = f"{format_num_short(lmax)}{unit_suffix}"
        if val > lmax + 1e-12:
            return "violation", f"{label}: {v_str} > {max_str}"
        if margin > 0:
            bounds = compute_buffer_bounds(op, lmin, lmax, margin)
            warn_low = bounds["warn_low"]
            if warn_low is not None and val >= warn_low - 1e-12:
                return "warning", f"{label}: {v_str} в буферной зоне (порог ≤ {max_str})"

    elif op == ">=" and lmin is not None:
        min_str = f"{format_num_short(lmin)}{unit_suffix}"
        if val < lmin - 1e-12:
            return "violation", f"{label}: {v_str} < {min_str}"
        if margin > 0:
            bounds = compute_buffer_bounds(op, lmin, lmax, margin)
            warn_high = bounds["warn_high"]
            if warn_high is not None and val <= warn_high + 1e-12:
                return "warning", f"{label}: {v_str} в буферной зоне (порог ≥ {min_str})"

    elif op == "between" and lmin is not None and lmax is not None:
        range_str = f"[{format_num_short(lmin)}; {format_num_short(lmax)}]{unit_suffix}"
        if val < lmin - 1e-12:
            return "violation", f"{label}: {v_str} < {format_num_short(lmin)}{unit_suffix} (вне {range_str})"
        if val > lmax + 1e-12:
            return "violation", f"{label}: {v_str} > {format_num_short(lmax)}{unit_suffix} (вне {range_str})"
        if margin > 0:
            bounds = compute_buffer_bounds(op, lmin, lmax, margin)
            low_edge = bounds.get("warn_low_edge")
            high_edge = bounds.get("warn_high_edge")
            if (low_edge is not None and val <= low_edge + 1e-12) or (
                high_edge is not None and val >= high_edge - 1e-12
            ):
                return "warning", f"{label}: {v_str} близко к границе {range_str}"

    return "normal", None


def risk_level(score: int) -> str:
    if score <= 6:
        return "low"
    if score <= 14:
        return "medium"
    return "high"


def default_pos_from_trl(trl: int | None) -> float:
    """Empirical R&D probability of technical success (%) suggested by NASA/ISO TRL."""
    mapping = {
        9: 95.0,
        8: 90.0,
        7: 80.0,
        6: 65.0,
        5: 50.0,
        4: 35.0,
        3: 25.0,
        2: 15.0,
        1: 10.0,
    }
    return mapping.get(trl or 0, 85.0)


def _solve_irr_pct(cash_flows: list[float]) -> float | None:
    """
    Computes unique Internal Rate of Return (%) via bisection when cash flows have
    a valid single sign change from initial investment (-CAPEX) to net inflows.
    """
    if not cash_flows or cash_flows[0] >= -1e-9:
        return None

    non_zero_signs = [1 if cf > 1e-9 else -1 for cf in cash_flows if abs(cf) > 1e-9]
    sign_changes = sum(
        1 for i in range(1, len(non_zero_signs)) if non_zero_signs[i] != non_zero_signs[i - 1]
    )
    if sign_changes != 1:
        return None

    def npv_at(rate: float) -> float:
        total = 0.0
        base = 1.0 + rate
        for t, cf in enumerate(cash_flows):
            total += cf / (base**t)
        return total

    low = -0.95
    high = 50.0  # +5000%
    f_low = npv_at(low)
    f_high = npv_at(high)
    if f_low * f_high > 0:
        return None

    for _ in range(80):
        mid = 0.5 * (low + high)
        f_mid = npv_at(mid)
        if abs(f_mid) < 1e-9:
            return round(mid * 100.0, 2)
        if f_low * f_mid <= 0:
            high = mid
            f_high = f_mid
        else:
            low = mid
            f_low = f_mid

    return round(0.5 * (low + high) * 100.0, 2)


def _compute_dpp_from_cfs(cash_flows: list[float], rate: float) -> float | None:
    """
    Computes Discounted (or Simple when rate=0) Payback Period from an arbitrary
    cash flow schedule [CF_0, CF_1, ..., CF_N] using fractional-year interpolation.
    """
    if not cash_flows:
        return None
    if cash_flows[0] >= -1e-9:
        return 0.0 if any(cf > 0 for cf in cash_flows[1:]) else None

    cum = cash_flows[0]
    base = 1.0 + rate
    for t, cf_t in enumerate(cash_flows[1:], start=1):
        dcf_t = cf_t / (base**t)
        next_cum = cum + dcf_t
        if cum < 0 and next_cum >= -1e-9 and dcf_t > 0:
            frac = (-cum) / dcf_t
            return round((t - 1) + frac, 2)
        cum = next_cum
    return None


def _compute_dpp_years(
    capex_total: float,
    net_annual_effect: float,
    salvage_value: float,
    horizon: int,
    rate: float,
) -> float | None:
    """
    Computes Discounted Payback Period (years) with fractional-year linear interpolation.
    Returns None if cumulative discounted cash flows do not recover CAPEX within `horizon`.
    """
    if capex_total <= 0:
        return 0.0 if net_annual_effect > 0 else None
    cfs = [-capex_total] + [net_annual_effect] * (horizon - 1) + [net_annual_effect + salvage_value]
    return _compute_dpp_from_cfs(cfs, rate)


def compute_study_analytics(study: Study) -> dict[str, Any]:
    """
    Computes the complete state of an R&D study:
    - Enriched column definitions with dependencies & buffer bounds
    - Evaluated variants (including formula values, cell statuses, deal-breaker status & reasons)
    - Trade Study ranking & Min-Max normalization with weight auto-normalization
    - TEO side-by-side metrics for Top-3 (or manually pinned finalists)
    - Risk Matrix with P*I index and severity color classification
    - Rejected variants (Audit Trail)
    """
    col_dicts: list[dict[str, Any]] = []
    formula_deps_map: dict[str, list[str]] = {}
    parsed_formulas: dict[str, ast.Expression] = {}

    for col in sorted(study.columns, key=lambda c: (c.order_index, c.id)):
        deps: list[str] = []
        if col.data_type == "formula" and col.formula_expr:
            try:
                tree, deps = parse_formula(col.formula_expr)
                parsed_formulas[col.key] = tree
                formula_deps_map[col.key] = deps
            except FormulaError:
                deps = []
        col_dicts.append(
            {
                "id": col.id,
                "study_id": col.study_id,
                "order_index": col.order_index,
                "key": col.key,
                "label": col.label,
                "data_type": col.data_type,
                "unit": col.unit,
                "formula_expr": col.formula_expr,
                "limit_op": col.limit_op or "none",
                "limit_min": col.limit_min,
                "limit_max": col.limit_max,
                "warn_margin_pct": col.warn_margin_pct,
                "is_scoring": col.is_scoring,
                "score_direction": col.score_direction,
                "weight_pct": col.weight_pct,
                "dependencies": deps,
                "buffer_bounds": compute_buffer_bounds(
                    col.limit_op, col.limit_min, col.limit_max, col.warn_margin_pct
                ),
            }
        )

    for cd in col_dicts:
        if cd["data_type"] == "formula":
            cd["all_dependencies"] = resolve_transitive_dependencies(cd["key"], formula_deps_map)
        else:
            cd["all_dependencies"] = []

    try:
        topo_formula_keys = validate_and_sort_columns(col_dicts)
    except FormulaError:
        topo_formula_keys = [c["key"] for c in col_dicts if c["data_type"] == "formula"]

    col_by_key = {c["key"]: c for c in col_dicts}

    # Evaluate every variant
    evaluated_variants: list[dict[str, Any]] = []
    for var in study.variants:
        raw_vals = var.values_dict
        computed_values: dict[str, Any] = {}
        numeric_env: dict[str, float | None] = {
            "trl": float(var.trl) if var.trl is not None else None
        }

        for col in col_dicts:
            key = col["key"]
            dtype = col["data_type"]
            raw_v = raw_vals.get(key)
            if dtype == "text":
                computed_values[key] = "" if raw_v is None else str(raw_v)
            elif dtype == "number":
                if raw_v is None or raw_v == "" or isinstance(raw_v, bool):
                    computed_values[key] = None
                    numeric_env[key] = None
                else:
                    try:
                        fv = float(raw_v)
                        if math.isfinite(fv):
                            computed_values[key] = fv
                            numeric_env[key] = fv
                        else:
                            computed_values[key] = None
                            numeric_env[key] = None
                    except (ValueError, TypeError):
                        computed_values[key] = None
                        numeric_env[key] = None

        for f_key in topo_formula_keys:
            tree = parsed_formulas.get(f_key)
            if tree is not None:
                res = evaluate_formula(tree, numeric_env)
            else:
                res = None
            computed_values[f_key] = res
            numeric_env[f_key] = res

        cell_status: dict[str, str] = {}
        violation_reasons: list[str] = []
        warning_reasons: list[str] = []

        for col in col_dicts:
            key = col["key"]
            if col["data_type"] == "text":
                cell_status[key] = "normal"
                continue
            status, reason = evaluate_cell_limit(computed_values.get(key), col)
            cell_status[key] = status
            if status == "violation" and reason:
                violation_reasons.append(reason)
            elif status == "warning" and reason:
                warning_reasons.append(reason)

        if violation_reasons:
            deal_status = "rejected"
        elif warning_reasons:
            deal_status = "warning"
        else:
            deal_status = "passed"

        evaluated_variants.append(
            {
                "id": var.id,
                "study_id": var.study_id,
                "name": var.name,
                "vendor": var.vendor,
                "trl": var.trl,
                "source_url": var.source_url,
                "notes": var.notes,
                "raw_values": raw_vals,
                "values": computed_values,
                "cell_status": cell_status,
                "deal_status": deal_status,
                "violation_reasons": violation_reasons,
                "warning_reasons": warning_reasons,
                "rejection_summary": "; ".join(violation_reasons),
            }
        )

    # Split passed vs rejected
    passed_variants = [v for v in evaluated_variants if v["deal_status"] != "rejected"]
    rejected_variants = [v for v in evaluated_variants if v["deal_status"] == "rejected"]

    # Trade Study scoring
    scoring_cols = [
        c for c in col_dicts if c["is_scoring"] and c["data_type"] in ("number", "formula")
    ]
    raw_weight_sum = sum(float(c["weight_pct"] or 0.0) for c in scoring_cols)
    weights_valid = (len(scoring_cols) == 0) or (abs(raw_weight_sum - 100.0) < 1e-4)

    norm_weights: dict[str, float] = {}
    for c in scoring_cols:
        w = float(c["weight_pct"] or 0.0)
        norm_weights[c["key"]] = (w / raw_weight_sum) if raw_weight_sum > 0 else 0.0

    # Methodology selection: 'gost_kz' (default) vs 'incose'
    methodology = (study.methodology or "gost_kz").strip()
    if methodology not in ("gost_kz", "incose"):
        methodology = "gost_kz"

    # Min / Max / Mean per scoring column across passed candidates + GOST 2.116 baseline reference
    base_var = None
    if study.baseline_variant_id is not None:
        base_var = next(
            (v for v in evaluated_variants if v["id"] == study.baseline_variant_id), None
        )

    col_stats: dict[str, dict[str, float | None]] = {}
    baseline_values: dict[str, float | None] = {}
    for c in scoring_cols:
        key = c["key"]
        present = [
            float(v["values"][key])
            for v in passed_variants
            if v["values"].get(key) is not None
        ]
        if present:
            mean_v = sum(present) / len(present)
            col_stats[key] = {"min": min(present), "max": max(present), "mean": mean_v}
        else:
            col_stats[key] = {"min": None, "max": None, "mean": None}

        if base_var is not None and base_var["values"].get(key) is not None:
            baseline_values[key] = float(base_var["values"][key])
        else:
            baseline_values[key] = col_stats[key]["mean"]

    baseline_info = {
        "variant_id": base_var["id"] if base_var is not None else None,
        "name": (
            base_var["name"]
            if base_var is not None
            else "Средний уровень выборки (авто-эталон ГОСТ 2.116)"
        ),
        "is_auto": base_var is None,
        "values": baseline_values,
    }

    trade_ranking: list[dict[str, Any]] = []
    for v in passed_variants:
        norm_scores: dict[str, float] = {}
        weighted_contributions: dict[str, float] = {}
        missing_criteria: list[str] = []
        total_score = 0.0
        k_tu_acc = 0.0

        for c in scoring_cols:
            key = c["key"]
            val = v["values"].get(key)
            stats = col_stats[key]
            vmin, vmax = stats["min"], stats["max"]
            p_base = baseline_values.get(key)

            if methodology == "gost_kz":
                # GOST 2.116 / GOST 15467 Qualimetry: relative indicator q_i vs baseline P_base
                if val is None or p_base is None:
                    q_i = 0.0
                    if val is None:
                        missing_criteria.append(c["label"])
                else:
                    fval = float(val)
                    if abs(fval - p_base) < 1e-12:
                        q_i = 1.0
                    elif fval > 0 and p_base > 0:
                        if c["score_direction"] == "max":
                            q_i = fval / p_base
                        else:
                            q_i = p_base / fval
                    else:
                        # Positive scale shift when values <= 0 (e.g. Celsius temperature)
                        floor_v = min(vmin if vmin is not None else 0.0, p_base, fval, 0.0)
                        shift = abs(floor_v) + 1.0
                        pv_pos = fval + shift
                        pb_pos = p_base + shift
                        q_i = (pv_pos / pb_pos) if c["score_direction"] == "max" else (pb_pos / pv_pos)

                w_contrib_ktu = norm_weights[key] * q_i
                k_tu_acc += w_contrib_ktu
                norm_scores[key] = round(q_i, 6)
                weighted_contributions[key] = round(w_contrib_ktu, 4)
                total_score += 100.0 * w_contrib_ktu
            else:
                # International INCOSE / NASA MCDA: Min-Max [0; 1] normalization
                if val is None or vmin is None or vmax is None:
                    x_norm = 0.0
                    if val is None:
                        missing_criteria.append(c["label"])
                elif abs(vmax - vmin) < 1e-12:
                    x_norm = 1.0
                elif c["score_direction"] == "max":
                    x_norm = (float(val) - vmin) / (vmax - vmin)
                else:
                    x_norm = (vmax - float(val)) / (vmax - vmin)

                contrib = 100.0 * norm_weights[key] * x_norm
                norm_scores[key] = round(x_norm, 6)
                weighted_contributions[key] = round(contrib, 4)
                total_score += contrib
                k_tu_acc += norm_weights[key] * x_norm

        k_tu_val = round(k_tu_acc, 4)
        if k_tu_val > 1.02:
            gost_verdict = "Превосходит базовый уровень"
        elif k_tu_val >= 0.98:
            gost_verdict = "Соответствует базовому уровню"
        else:
            gost_verdict = "Уступает базовому образцу"

        trade_ranking.append(
            {
                "variant_id": v["id"],
                "name": v["name"],
                "vendor": v["vendor"],
                "trl": v["trl"],
                "is_baseline": base_var is not None and v["id"] == base_var["id"],
                "deal_status": v["deal_status"],
                "values": v["values"],
                "norm_scores": norm_scores,
                "weighted_contributions": weighted_contributions,
                "missing_criteria": missing_criteria,
                "k_tu": k_tu_val,
                "gost_verdict": gost_verdict,
                "total_score": round(total_score, 2),
                "_raw_score": total_score,
            }
        )

    trade_ranking.sort(
        key=lambda item: (
            -item["_raw_score"],
            0 if item["deal_status"] == "passed" else 1,
            -(item["trl"] or 0),
            item["variant_id"],
        )
    )

    for idx, item in enumerate(trade_ranking, start=1):
        item["rank"] = idx
        item["is_top3"] = idx <= 3
        del item["_raw_score"]

    # Determine finalists (manual override up to 3 passed variants, or automatic Top-3)
    passed_id_set = {item["variant_id"] for item in trade_ranking}
    rank_by_id = {item["variant_id"]: item for item in trade_ranking}
    manual_ids = [vid for vid in study.finalist_ids if vid in passed_id_set][:3]
    is_manual_finalists = len(manual_ids) > 0
    if is_manual_finalists:
        finalist_ids = manual_ids
    else:
        finalist_ids = [item["variant_id"] for item in trade_ranking[:3]]

    # TEO calculations for finalists (and map all stored TEO rows)
    teo_by_variant: dict[int, TeoEntry] = {t.variant_id: t for t in study.teo_entries}
    horizon = max(1, int(study.horizon_years or 5))
    discount_rate_pct = float(
        study.discount_rate_pct
        if study.discount_rate_pct is not None
        else (16.0 if methodology == "gost_kz" else 12.0)
    )
    discount_rate_pct = max(0.0, min(100.0, discount_rate_pct))
    r_dec = discount_rate_pct / 100.0

    cit_rate_pct = float(study.cit_rate_pct if study.cit_rate_pct is not None else 20.0)
    cit_rate_pct = max(0.0, min(60.0, cit_rate_pct))
    vat_rate_pct = float(study.vat_rate_pct if study.vat_rate_pct is not None else 16.0)
    vat_rate_pct = max(0.0, min(50.0, vat_rate_pct))
    vat_recoverable = True if study.vat_recoverable is None else bool(study.vat_recoverable)
    niokr_tax_incentive = (
        True if study.niokr_tax_incentive is None else bool(study.niokr_tax_incentive)
    )
    funding_source = study.funding_source or "own"
    exchange_rate_kzt = float(
        study.exchange_rate_kzt if study.exchange_rate_kzt is not None else 500.0
    )
    if exchange_rate_kzt <= 0:
        exchange_rate_kzt = 500.0

    cur_clean = (study.currency or "$").strip()
    if cur_clean == "₸":
        to_kzt = 1.0
        to_usd = 1.0 / exchange_rate_kzt
    else:
        to_usd = 1.0
        to_kzt = exchange_rate_kzt

    # Annuity & terminal discount factors
    if r_dec <= 1e-12:
        annuity_factor = float(horizon)
        terminal_df = 1.0
    else:
        terminal_df = (1.0 + r_dec) ** (-horizon)
        annuity_factor = (1.0 - terminal_df) / r_dec

    finalist_teo: list[dict[str, Any]] = []
    for vid in finalist_ids:
        r_info = rank_by_id[vid]
        t_row = teo_by_variant.get(vid)

        capex_purchase = float(t_row.capex_purchase or 0.0) if t_row else 0.0
        capex_delivery = float(t_row.capex_delivery or 0.0) if t_row else 0.0
        capex_nre = float(t_row.capex_nre or 0.0) if t_row else 0.0
        capex_integration = float(t_row.capex_integration or 0.0) if t_row else 0.0
        capex_training = float(t_row.capex_training or 0.0) if t_row else 0.0

        opex_maintenance = float(t_row.opex_maintenance or 0.0) if t_row else 0.0
        opex_consumables = float(t_row.opex_consumables or 0.0) if t_row else 0.0
        opex_licenses = float(t_row.opex_licenses or 0.0) if t_row else 0.0
        opex_energy = float(t_row.opex_energy or 0.0) if t_row else 0.0

        annual_benefit = float(t_row.annual_benefit or 0.0) if t_row else 0.0
        salvage_value = float(t_row.salvage_value or 0.0) if t_row else 0.0
        local_content_pct = (
            float(t_row.local_content_pct or 0.0) if t_row is not None else 0.0
        )
        local_content_pct = max(0.0, min(100.0, local_content_pct))
        pos_pct = (
            float(t_row.pos_pct)
            if (t_row is not None and t_row.pos_pct is not None)
            else default_pos_from_trl(r_info.get("trl"))
        )
        pos_pct = max(1.0, min(100.0, pos_pct))
        pos_prob = pos_pct / 100.0

        capex_total = (
            capex_purchase
            + capex_delivery
            + capex_nre
            + capex_integration
            + capex_training
        )
        opex_yearly = opex_maintenance + opex_consumables + opex_licenses + opex_energy

        # Kazakhstan VAT (НДС РК) handling on equipment, logistics & installation
        vatable_capex = capex_purchase + capex_delivery + capex_integration
        vat_amount = vatable_capex * (vat_rate_pct / 100.0)
        unrecoverable_vat = 0.0 if vat_recoverable else vat_amount
        capex_effective = (
            capex_total + unrecoverable_vat if methodology == "gost_kz" else capex_total
        )

        # Lifecycle Costs (Nominal TCO, Discounted PV TCO / LCC, Equivalent Annual Cost EAC)
        tco = capex_effective + horizon * opex_yearly - salvage_value
        pv_tco = capex_effective + annuity_factor * opex_yearly - terminal_df * salvage_value
        eac = pv_tco / annuity_factor if annuity_factor > 0 else pv_tco

        # Pre-tax Cash flows & DCF Investment KPIs (International INCOSE baseline)
        net_effect = annual_benefit - opex_yearly
        pv_inflows = annuity_factor * net_effect + terminal_df * salvage_value
        npv = -capex_effective + pv_inflows

        if pv_inflows > 0:
            rnpv = -capex_effective + pos_prob * pv_inflows
        else:
            rnpv = npv

        if capex_effective > 0:
            pi_val: float | None = round(pv_inflows / capex_effective, 2)
        else:
            pi_val = None

        cash_flows = [-capex_effective] + [net_effect] * (horizon - 1) + [net_effect + salvage_value]
        irr_pct = _solve_irr_pct(cash_flows)

        if net_effect > 0:
            payback_years: float | None = round(capex_effective / net_effect, 2)
        else:
            payback_years = None

        dpp_years = _compute_dpp_years(
            capex_total=capex_effective,
            net_annual_effect=net_effect,
            salvage_value=salvage_value,
            horizon=horizon,
            rate=r_dec,
        )

        if capex_effective > 0:
            roi_pct: float | None = round(
                ((net_effect * horizon + salvage_value - capex_effective) / capex_effective) * 100.0, 2
            )
        else:
            roi_pct = None

        # GOST & Kazakhstan Regional НИОКР Metrics (З_пр, Э_год, КПН 20%, амортизация, вычет НИОКР НК РК)
        z_pr = opex_yearly + r_dec * capex_effective
        econ_effect_yearly = net_effect - r_dec * capex_effective

        fixed_assets = vatable_capex + unrecoverable_vat
        annual_depreciation = max(0.0, (fixed_assets - max(0.0, salvage_value)) / horizon)
        niokr_spend = capex_nre + capex_training
        # Tax Code of RK: 100% deduction + 50% additional taxable income reduction (150% * CIT%) when incentive active
        niokr_tax_shield = (
            niokr_spend * 1.5 * (cit_rate_pct / 100.0) if niokr_tax_incentive else 0.0
        )
        taxable_ebt = net_effect - annual_depreciation
        annual_cit = max(0.0, taxable_ebt * (cit_rate_pct / 100.0))
        net_effect_after_cit = net_effect - annual_cit

        after_tax_cfs: list[float] = [-capex_effective]
        for t_yr in range(1, horizon + 1):
            cf_t = net_effect_after_cit
            if t_yr == 1:
                cf_t += niokr_tax_shield
            if t_yr == horizon:
                cf_t += salvage_value
            after_tax_cfs.append(cf_t)

        pv_inflows_after_cit = sum(
            cf_t / ((1.0 + r_dec) ** t_yr) for t_yr, cf_t in enumerate(after_tax_cfs[1:], start=1)
        )
        chdd = -capex_effective + pv_inflows_after_cit
        chdd_ugt = (
            -capex_effective + pos_prob * pv_inflows_after_cit
            if pv_inflows_after_cit > 0
            else chdd
        )
        vnd_pct = _solve_irr_pct(after_tax_cfs)
        id_index = (
            round(pv_inflows_after_cit / capex_effective, 2) if capex_effective > 0 else None
        )
        tok_simple = _compute_dpp_from_cfs(after_tax_cfs, 0.0)
        tok_disc = _compute_dpp_from_cfs(after_tax_cfs, r_dec)

        # INCOSE Cost-Effectiveness ratio: Discounted LCC per 1 point of Trade Study technical score
        t_score = float(r_info["total_score"])
        k_tu_fin = float(r_info["k_tu"])
        if t_score > 0 and pv_tco > 0:
            cost_per_score: float | None = round(pv_tco / t_score, 2)
        else:
            cost_per_score = None

        finalist_teo.append(
            {
                "variant_id": vid,
                "name": r_info["name"],
                "vendor": r_info["vendor"],
                "trl": r_info["trl"],
                "is_baseline": r_info["is_baseline"],
                "rank": r_info["rank"],
                "k_tu": k_tu_fin,
                "gost_verdict": r_info["gost_verdict"],
                "total_score": t_score,
                "horizon_years": horizon,
                "discount_rate_pct": round(discount_rate_pct, 2),
                "capex_purchase": capex_purchase,
                "capex_delivery": capex_delivery,
                "capex_nre": capex_nre,
                "capex_integration": capex_integration,
                "capex_training": capex_training,
                "capex_total": round(capex_total, 2),
                "vat_amount": round(vat_amount, 2),
                "unrecoverable_vat": round(unrecoverable_vat, 2),
                "capex_effective": round(capex_effective, 2),
                "opex_maintenance": opex_maintenance,
                "opex_consumables": opex_consumables,
                "opex_licenses": opex_licenses,
                "opex_energy": opex_energy,
                "opex_yearly": round(opex_yearly, 2),
                "annual_benefit": annual_benefit,
                "salvage_value": salvage_value,
                "pos_pct": round(pos_pct, 1),
                "local_content_pct": round(local_content_pct, 1),
                "tco": round(tco, 2),
                "pv_tco": round(pv_tco, 2),
                "eac": round(eac, 2),
                "z_pr": round(z_pr, 2),
                "econ_effect_yearly": round(econ_effect_yearly, 2),
                "annual_depreciation": round(annual_depreciation, 2),
                "annual_cit": round(annual_cit, 2),
                "niokr_tax_shield": round(niokr_tax_shield, 2),
                "net_effect_after_cit": round(net_effect_after_cit, 2),
                "net_annual_effect": round(net_effect, 2),
                "pv_inflows": round(pv_inflows, 2),
                "pv_inflows_after_cit": round(pv_inflows_after_cit, 2),
                "npv": round(npv, 2),
                "rnpv": round(rnpv, 2),
                "chdd": round(chdd, 2),
                "chdd_ugt": round(chdd_ugt, 2),
                "pi": pi_val,
                "pi_display": f"{pi_val:.2f}" if pi_val is not None else "—",
                "id_index": id_index,
                "id_display": f"{id_index:.2f}" if id_index is not None else "—",
                "irr_pct": irr_pct,
                "irr_display": f"{irr_pct:.1f}%" if irr_pct is not None else "—",
                "vnd_pct": vnd_pct,
                "vnd_display": f"{vnd_pct:.1f}%" if vnd_pct is not None else "—",
                "payback_years": payback_years,
                "payback_display": f"{payback_years:.2f} лет" if payback_years is not None else "Не окупается",
                "dpp_years": dpp_years,
                "dpp_display": (
                    f"{dpp_years:.2f} лет"
                    if dpp_years is not None
                    else f"Не окуп. за {horizon} л."
                ),
                "tok_simple": tok_simple,
                "tok_simple_display": (
                    f"{tok_simple:.2f} лет" if tok_simple is not None else "Не окупается"
                ),
                "tok_disc": tok_disc,
                "tok_disc_display": (
                    f"{tok_disc:.2f} лет"
                    if tok_disc is not None
                    else f"Не окуп. за {horizon} л."
                ),
                "roi_pct": roi_pct,
                "roi_display": f"{roi_pct:.1f}%" if roi_pct is not None else "—",
                "cost_per_score": cost_per_score,
                "cash_flows": [round(x, 2) for x in cash_flows],
                "after_tax_cash_flows": [round(x, 2) for x in after_tax_cfs],
                "dual_currency": {
                    "exchange_rate_kzt": round(exchange_rate_kzt, 2),
                    "usd": {
                        "capex_total": round(capex_total * to_usd, 2),
                        "vat_amount": round(vat_amount * to_usd, 2),
                        "capex_effective": round(capex_effective * to_usd, 2),
                        "opex_yearly": round(opex_yearly * to_usd, 2),
                        "annual_benefit": round(annual_benefit * to_usd, 2),
                        "salvage_value": round(salvage_value * to_usd, 2),
                        "z_pr": round(z_pr * to_usd, 2),
                        "pv_tco": round(pv_tco * to_usd, 2),
                        "econ_effect_yearly": round(econ_effect_yearly * to_usd, 2),
                        "niokr_tax_shield": round(niokr_tax_shield * to_usd, 2),
                        "net_effect_after_cit": round(net_effect_after_cit * to_usd, 2),
                        "chdd": round(chdd * to_usd, 2),
                        "chdd_ugt": round(chdd_ugt * to_usd, 2),
                    },
                    "kzt": {
                        "capex_total": round(capex_total * to_kzt, 2),
                        "vat_amount": round(vat_amount * to_kzt, 2),
                        "capex_effective": round(capex_effective * to_kzt, 2),
                        "opex_yearly": round(opex_yearly * to_kzt, 2),
                        "annual_benefit": round(annual_benefit * to_kzt, 2),
                        "salvage_value": round(salvage_value * to_kzt, 2),
                        "z_pr": round(z_pr * to_kzt, 2),
                        "pv_tco": round(pv_tco * to_kzt, 2),
                        "econ_effect_yearly": round(econ_effect_yearly * to_kzt, 2),
                        "niokr_tax_shield": round(niokr_tax_shield * to_kzt, 2),
                        "net_effect_after_cit": round(net_effect_after_cit * to_kzt, 2),
                        "chdd": round(chdd * to_kzt, 2),
                        "chdd_ugt": round(chdd_ugt * to_kzt, 2),
                    },
                },
            }
        )

    # GOST 2.116 Integral Quality Indicator I_кач = K_ту * (З_пр_эт / З_пр)
    if finalist_teo:
        base_fin = next((f for f in finalist_teo if f["is_baseline"]), None)
        if base_fin is not None and base_fin["z_pr"] > 0:
            ref_z_pr = base_fin["z_pr"]
        else:
            pos_z = [f["z_pr"] for f in finalist_teo if f["z_pr"] > 0]
            ref_z_pr = (sum(pos_z) / len(pos_z)) if pos_z else 0.0
        for fin in finalist_teo:
            if fin["z_pr"] > 0 and ref_z_pr > 0:
                fin["i_kach"] = round(fin["k_tu"] * (ref_z_pr / fin["z_pr"]), 3)
            else:
                fin["i_kach"] = None
    else:
        ref_z_pr = 0.0

    # INCOSE / AoA Pareto Frontier analysis across finalists (Maximize total_score, Minimize pv_tco)
    for fin in finalist_teo:
        dominator: dict[str, Any] | None = None
        for other in finalist_teo:
            if other["variant_id"] == fin["variant_id"]:
                continue
            better_or_eq_score = other["total_score"] >= fin["total_score"] - 1e-9
            lower_or_eq_cost = other["pv_tco"] <= fin["pv_tco"] + 1e-6
            strictly_better = (
                other["total_score"] > fin["total_score"] + 1e-6
                or other["pv_tco"] < fin["pv_tco"] - 1e-2
            )
            if better_or_eq_score and lower_or_eq_cost and strictly_better:
                dominator = other
                break
        if dominator is None:
            fin["is_pareto_optimal"] = True
            fin["pareto_label"] = "★ Парето-оптимален"
        else:
            fin["is_pareto_optimal"] = False
            fin["pareto_label"] = f"Доминируем (#{dominator['rank']})"

    # Risk Matrix
    var_name_map = {v["id"]: v["name"] for v in evaluated_variants}
    risk_items: list[dict[str, Any]] = []
    for r in study.risk_entries:
        p = int(r.probability)
        imp = int(r.impact)
        idx_score = p * imp
        risk_items.append(
            {
                "id": r.id,
                "study_id": r.study_id,
                "variant_id": r.variant_id,
                "variant_name": var_name_map.get(r.variant_id, f"#{r.variant_id}"),
                "is_finalist": r.variant_id in finalist_ids,
                "description": r.description,
                "probability": p,
                "impact": imp,
                "risk_index": idx_score,
                "severity": risk_level(idx_score),
                "mitigation": r.mitigation,
            }
        )

    return {
        "study": {
            "id": study.id,
            "title": study.title,
            "goal": study.goal,
            "author": study.author,
            "methodology": methodology,
            "baseline_variant_id": study.baseline_variant_id,
            "topic_code": study.topic_code or "",
            "udk_code": study.udk_code or "",
            "org_name": study.org_name or "",
            "approver_info": study.approver_info or "",
            "funding_source": funding_source,
            "currency": cur_clean,
            "exchange_rate_kzt": round(exchange_rate_kzt, 2),
            "horizon_years": horizon,
            "discount_rate_pct": round(discount_rate_pct, 2),
            "cit_rate_pct": round(cit_rate_pct, 2),
            "vat_rate_pct": round(vat_rate_pct, 2),
            "vat_recoverable": vat_recoverable,
            "niokr_tax_incentive": niokr_tax_incentive,
            "finalist_ids": study.finalist_ids,
            "active_finalist_ids": finalist_ids,
            "is_manual_finalists": is_manual_finalists,
            "created_at": study.created_at.isoformat() if study.created_at else None,
            "updated_at": study.updated_at.isoformat() if study.updated_at else None,
        },
        "columns": col_dicts,
        "variants": evaluated_variants,
        "summary": {
            "methodology": methodology,
            "total_variants": len(evaluated_variants),
            "passed_count": len(passed_variants),
            "warning_count": sum(1 for v in evaluated_variants if v["deal_status"] == "warning"),
            "rejected_count": len(rejected_variants),
            "scoring_columns_count": len(scoring_cols),
            "raw_weight_sum": round(raw_weight_sum, 2),
            "weights_valid": weights_valid,
        },
        "trade_study": {
            "methodology": methodology,
            "baseline": baseline_info,
            "scoring_columns": [
                {
                    "key": c["key"],
                    "label": c["label"],
                    "unit": c["unit"],
                    "score_direction": c["score_direction"],
                    "weight_pct": c["weight_pct"],
                    "normalized_weight_pct": round(norm_weights[c["key"]] * 100.0, 2),
                    "min_val": col_stats[c["key"]]["min"],
                    "max_val": col_stats[c["key"]]["max"],
                    "baseline_val": baseline_values.get(c["key"]),
                }
                for c in scoring_cols
            ],
            "raw_weight_sum": round(raw_weight_sum, 2),
            "weights_valid": weights_valid,
            "ranking": trade_ranking,
        },
        "teo": {
            "methodology": methodology,
            "horizon_years": horizon,
            "discount_rate_pct": round(discount_rate_pct, 2),
            "cit_rate_pct": round(cit_rate_pct, 2),
            "vat_rate_pct": round(vat_rate_pct, 2),
            "vat_recoverable": vat_recoverable,
            "niokr_tax_incentive": niokr_tax_incentive,
            "funding_source": funding_source,
            "annuity_factor": round(annuity_factor, 6),
            "ref_z_pr": round(ref_z_pr, 2),
            "currency": cur_clean,
            "exchange_rate_kzt": round(exchange_rate_kzt, 2),
            "is_manual_finalists": is_manual_finalists,
            "finalists": finalist_teo,
        },
        "risks": risk_items,
        "rejected_variants": rejected_variants,
    }

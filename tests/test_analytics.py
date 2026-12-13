from __future__ import annotations

import json

import pytest

from app.engine.analytics import compute_study_analytics
from app.models import RiskEntry, Study, StudyColumn, TeoEntry, Variant


def _make_sample_study() -> Study:
    st = Study(
        id=1,
        title="Тестовое исследование",
        goal="Проверка расчётов",
        author="QA",
        methodology="incose",
        currency="₸",
        horizon_years=4,
        finalist_ids_json="[]",
    )
    st.columns = [
        StudyColumn(
            id=1,
            study_id=1,
            order_index=0,
            key="weight",
            label="Вес",
            data_type="number",
            unit="г",
            limit_op="<=",
            limit_max=250.0,
            warn_margin_pct=10.0,  # yellow: 225..250, red: > 250
            is_scoring=True,
            score_direction="min",
            weight_pct=40.0,
        ),
        StudyColumn(
            id=2,
            study_id=1,
            order_index=1,
            key="acc",
            label="Точность",
            data_type="number",
            unit="%",
            limit_op=">=",
            limit_min=80.0,
            warn_margin_pct=10.0,  # yellow: 80..88, red: < 80
            is_scoring=True,
            score_direction="max",
            weight_pct=40.0,  # total weight = 80% (!= 100%) -> auto-normalized to 50%/50%
        ),
        StudyColumn(
            id=3,
            study_id=1,
            order_index=2,
            key="temp",
            label="Температура",
            data_type="number",
            unit="°C",
            limit_op="between",
            limit_min=0.0,
            limit_max=100.0,
            warn_margin_pct=10.0,  # yellow: 0..10 and 90..100
            is_scoring=False,
            score_direction="max",
            weight_pct=0.0,
        ),
    ]
    st.variants = [
        # Variant 1: clean pass (weight=150, acc=95, temp=50)
        Variant(
            id=10,
            study_id=1,
            name="Кандидат А (лучший)",
            vendor="V1",
            trl=8,
            values_json=json.dumps({"weight": 150, "acc": 95, "temp": 50}),
        ),
        # Variant 2: yellow buffer on weight (240 in 225..250) and missing acc (soft mode -> warning, score 0 on acc)
        Variant(
            id=11,
            study_id=1,
            name="Кандидат Б (буфер + нет данных)",
            vendor="V2",
            trl=7,
            values_json=json.dumps({"weight": 240, "acc": None, "temp": 95}),
        ),
        # Variant 3: rejected due to weight 300 > 250 and temp -5 < 0
        Variant(
            id=12,
            study_id=1,
            name="Кандидат В (нарушитель)",
            vendor="V3",
            trl=9,
            values_json=json.dumps({"weight": 300, "acc": 99, "temp": -5}),
        ),
    ]
    st.teo_entries = [
        TeoEntry(
            id=1,
            study_id=1,
            variant_id=10,
            capex_purchase=1000.0,
            capex_delivery=200.0,
            capex_integration=300.0,
            capex_training=500.0,  # CAPEX = 2000
            opex_maintenance=100.0,
            opex_consumables=50.0,
            opex_licenses=50.0,
            opex_energy=100.0,  # OPEX = 300/yr
            annual_benefit=1300.0,  # E_net = 1000/yr, TCO_4 = 2000 + 4*300 = 3200, PP = 2.0, ROI_4 = (4000-2000)/2000 = 100%
        ),
        TeoEntry(
            id=2,
            study_id=1,
            variant_id=11,
            capex_purchase=0.0,  # CAPEX = 0 -> ROI = None ("—")
            opex_maintenance=500.0,
            annual_benefit=200.0,  # E_net = -300 <= 0 -> PP = None ("Не окупается")
        ),
    ]
    st.risk_entries = [
        RiskEntry(id=1, study_id=1, variant_id=10, description="Низкий", probability=2, impact=3, mitigation="M1"),
        RiskEntry(id=2, study_id=1, variant_id=10, description="Средний", probability=3, impact=4, mitigation="M2"),
        RiskEntry(id=3, study_id=1, variant_id=11, description="Высокий", probability=5, impact=4, mitigation="M3"),
    ]
    return st


def test_deal_breakers_soft_missing_mode_and_auto_normalized_weights() -> None:
    st = _make_sample_study()
    res = compute_study_analytics(st)

    assert res["summary"]["total_variants"] == 3
    assert res["summary"]["passed_count"] == 2
    assert res["summary"]["warning_count"] == 1
    assert res["summary"]["rejected_count"] == 1
    assert res["summary"]["weights_valid"] is False
    assert res["summary"]["raw_weight_sum"] == pytest.approx(80.0)

    # Check variant statuses
    v_map = {v["id"]: v for v in res["variants"]}
    assert v_map[10]["deal_status"] == "passed"
    assert v_map[11]["deal_status"] == "warning"
    assert v_map[11]["cell_status"]["weight"] == "warning"
    assert v_map[11]["cell_status"]["acc"] == "warning"  # Soft mode missing data
    assert v_map[11]["cell_status"]["temp"] == "warning"  # 95 in 90..100 buffer
    assert v_map[12]["deal_status"] == "rejected"
    assert "Вес: 300 г > 250 г" in v_map[12]["rejection_summary"]

    # Check Trade Study: weights 40/40 auto-normalized to 50%/50%
    # Candidate A: weight=150 (best of [150, 240] -> norm 1.0), acc=95 (only non-null -> min=max=95 -> norm 1.0)
    # => Total score = 100.0
    # Candidate B: weight=240 (worst -> norm 0.0), acc=None (missing -> norm 0.0) => Total score = 0.0
    ranking = res["trade_study"]["ranking"]
    assert len(ranking) == 2
    assert ranking[0]["variant_id"] == 10
    assert ranking[0]["total_score"] == pytest.approx(100.0)
    assert ranking[1]["variant_id"] == 11
    assert ranking[1]["total_score"] == pytest.approx(0.0)

    # Check TEO calculations & edge-case guards
    teo_map = {f["variant_id"]: f for f in res["teo"]["finalists"]}
    f10 = teo_map[10]
    assert f10["capex_total"] == pytest.approx(2000.0)
    assert f10["opex_yearly"] == pytest.approx(300.0)
    assert f10["tco"] == pytest.approx(3200.0)
    assert f10["net_annual_effect"] == pytest.approx(1000.0)
    assert f10["payback_years"] == pytest.approx(2.0)
    assert f10["roi_pct"] == pytest.approx(100.0)

    f11 = teo_map[11]
    assert f11["net_annual_effect"] == pytest.approx(-300.0)
    assert f11["payback_years"] is None
    assert f11["payback_display"] == "Не окупается"
    assert f11["roi_pct"] is None
    assert f11["roi_display"] == "—"

    # Check Risk severities
    sev_by_id = {r["id"]: (r["risk_index"], r["severity"]) for r in res["risks"]}
    assert sev_by_id[1] == (6, "low")
    assert sev_by_id[2] == (12, "medium")
    assert sev_by_id[3] == (20, "high")


def test_professional_dcf_rnpv_irr_and_incose_pareto() -> None:
    st = _make_sample_study()
    st.horizon_years = 3
    st.discount_rate_pct = 10.0

    # Variant 10: Score 100, CAPEX (incl NRE) = 3000, OPEX = 200, Benefit = 1700 => E_net = 1500, Salvage = 300, PoS = 80%
    st.teo_entries[0].capex_purchase = 1000.0
    st.teo_entries[0].capex_delivery = 200.0
    st.teo_entries[0].capex_nre = 1000.0
    st.teo_entries[0].capex_integration = 500.0
    st.teo_entries[0].capex_training = 300.0  # Total CAPEX = 3000
    st.teo_entries[0].opex_maintenance = 200.0
    st.teo_entries[0].opex_consumables = 0.0
    st.teo_entries[0].opex_licenses = 0.0
    st.teo_entries[0].opex_energy = 0.0  # OPEX = 200
    st.teo_entries[0].annual_benefit = 1700.0  # E_net = 1500
    st.teo_entries[0].salvage_value = 300.0
    st.teo_entries[0].pos_pct = 80.0

    # Variant 11: Lower Score (0) AND higher PV TCO => must be Pareto-dominated by Variant 10!
    st.teo_entries[1].capex_purchase = 4500.0
    st.teo_entries[1].capex_nre = 1500.0
    st.teo_entries[1].opex_maintenance = 500.0
    st.teo_entries[1].annual_benefit = 0.0  # Cost-only case
    st.teo_entries[1].salvage_value = -200.0  # Disposal cost at end of life!
    st.teo_entries[1].pos_pct = 60.0

    res = compute_study_analytics(st)
    teo_map = {f["variant_id"]: f for f in res["teo"]["finalists"]}
    f10 = teo_map[10]
    f11 = teo_map[11]

    # Annuity factor A(10%, 3) = (1 - 1.1^-3)/0.1 = 2.48685199; D_3 = 1.1^-3 = 0.7513148
    ann = (1.0 - 1.1 ** (-3)) / 0.1
    d3 = 1.1 ** (-3)

    assert f10["capex_total"] == pytest.approx(3000.0)
    assert f10["tco"] == pytest.approx(3000.0 + 3 * 200.0 - 300.0)
    assert f10["pv_tco"] == pytest.approx(3000.0 + ann * 200.0 - d3 * 300.0, abs=0.02)
    assert f10["eac"] == pytest.approx(f10["pv_tco"] / ann, abs=0.02)

    expected_pv_in = ann * 1500.0 + d3 * 300.0
    expected_npv = -3000.0 + expected_pv_in
    expected_rnpv = -3000.0 + 0.80 * expected_pv_in
    assert f10["npv"] == pytest.approx(expected_npv, abs=0.02)
    assert f10["rnpv"] == pytest.approx(expected_rnpv, abs=0.02)
    assert f10["rnpv"] < f10["npv"]
    assert f10["pi"] == pytest.approx(expected_pv_in / 3000.0, abs=0.01)

    # Verify IRR root: NPV evaluated at IRR must be ~0
    assert f10["irr_pct"] is not None
    r_irr = f10["irr_pct"] / 100.0
    cfs = [-3000.0, 1500.0, 1500.0, 1800.0]
    npv_at_irr = sum(cf / ((1.0 + r_irr) ** t) for t, cf in enumerate(cfs))
    assert abs(npv_at_irr) < 1.0  # within rounding of 0.01% IRR

    # DPP must be strictly greater than simple PP when r = 10% > 0
    assert f10["dpp_years"] is not None
    assert f10["dpp_years"] > f10["payback_years"]

    # Pareto dominance & cost-only rNPV guard
    assert f10["is_pareto_optimal"] is True
    assert f11["is_pareto_optimal"] is False
    assert "Доминируем" in f11["pareto_label"]
    # On cost-only f11 (pv_inflows < 0), lower PoS (60%) must NOT artificially improve rNPV over NPV
    assert f11["rnpv"] == pytest.approx(f11["npv"])

    # Zero discount rate consistency check (r = 0% => PV_TCO == TCO and DPP == PP when salvage=0)
    st.discount_rate_pct = 0.0
    st.teo_entries[0].salvage_value = 0.0
    res_zero = compute_study_analytics(st)
    fz = {f["variant_id"]: f for f in res_zero["teo"]["finalists"]}[10]
    assert fz["pv_tco"] == pytest.approx(fz["tco"])
    assert fz["dpp_years"] == pytest.approx(fz["payback_years"])


def test_gost_2116_qualimetry_and_kazakhstan_regional_teo() -> None:
    st = _make_sample_study()
    # Default methodology when None must resolve to 'gost_kz'
    st.methodology = None  # type: ignore[assignment]
    st.baseline_variant_id = 11  # Variant 11 is baseline analog (weight=240, acc=85)
    st.variants[1].values_json = json.dumps({"weight": 240, "acc": 85, "temp": 50})
    st.horizon_years = 5
    st.discount_rate_pct = 16.0
    st.cit_rate_pct = 20.0
    st.vat_rate_pct = 16.0
    st.vat_recoverable = True
    st.niokr_tax_incentive = True

    st.teo_entries[0].capex_purchase = 10_000_000.0
    st.teo_entries[0].capex_delivery = 1_000_000.0
    st.teo_entries[0].capex_nre = 5_000_000.0
    st.teo_entries[0].capex_integration = 2_000_000.0
    st.teo_entries[0].capex_training = 1_000_000.0  # K_full = 19,000,000
    st.teo_entries[0].opex_maintenance = 2_000_000.0
    st.teo_entries[0].opex_consumables = 0.0
    st.teo_entries[0].opex_licenses = 0.0
    st.teo_entries[0].opex_energy = 0.0
    st.teo_entries[0].annual_benefit = 12_000_000.0
    st.teo_entries[0].salvage_value = 1_000_000.0
    st.teo_entries[0].pos_pct = 90.0
    st.teo_entries[0].local_content_pct = 65.0

    st.teo_entries[1].capex_purchase = 15_000_000.0
    st.teo_entries[1].opex_maintenance = 3_500_000.0
    st.teo_entries[1].annual_benefit = 10_000_000.0
    st.teo_entries[1].local_content_pct = 10.0

    res = compute_study_analytics(st)
    assert res["study"]["methodology"] == "gost_kz"

    # Check GOST 2.116 K_tu: baseline variant 11 must have K_tu == 1.0000;
    # Variant 10 (weight 150 < 240 => q_w = 240/150 = 1.6; acc 95 > 85 => q_a = 95/85 = 1.117647; weights 50/50)
    rk_by_id = {r["variant_id"]: r for r in res["trade_study"]["ranking"]}
    assert rk_by_id[11]["k_tu"] == pytest.approx(1.0)
    assert rk_by_id[11]["is_baseline"] is True
    expected_ktu_10 = 0.5 * (240.0 / 150.0) + 0.5 * (95.0 / 85.0)
    assert rk_by_id[10]["k_tu"] == pytest.approx(expected_ktu_10, abs=1e-4)
    assert rk_by_id[10]["gost_verdict"] == "Превосходит базовый уровень"

    # Check Kazakhstan TEO: З_пр, налоговый щит НИОКР (1.5 * 20% * (5M + 1M) = 1.8M), КПН 20%, ВЦ 65%, I_кач > 1.0
    f_by_id = {f["variant_id"]: f for f in res["teo"]["finalists"]}
    f10 = f_by_id[10]
    assert f10["local_content_pct"] == pytest.approx(65.0)
    assert f10["vat_amount"] == pytest.approx((10_000_000 + 1_000_000 + 2_000_000) * 0.16)
    assert f10["capex_effective"] == pytest.approx(19_000_000.0)
    assert f10["z_pr"] == pytest.approx(2_000_000.0 + 0.16 * 19_000_000.0)
    assert f10["niokr_tax_shield"] == pytest.approx(6_000_000.0 * 1.5 * 0.20)
    assert f10["i_kach"] is not None and f10["i_kach"] > 1.0
    assert f10["chdd"] > 0
    assert f10["chdd_ugt"] < f10["chdd"]
    assert f10["vnd_pct"] is not None and f10["vnd_pct"] > 16.0

    # Check unrecoverable VAT capitalizing into K_full
    st.vat_recoverable = False
    res_unrec = compute_study_analytics(st)
    f10_unrec = {f["variant_id"]: f for f in res_unrec["teo"]["finalists"]}[10]
    assert f10_unrec["capex_effective"] == pytest.approx(19_000_000.0 + f10["vat_amount"])

    # Check dual-currency ($ USD default and ₸ KZT parallel calculation via exchange_rate_kzt)
    st.currency = "$"
    st.exchange_rate_kzt = 500.0
    st.vat_recoverable = True
    st.teo_entries[0].capex_purchase = 20_000.0
    st.teo_entries[0].capex_delivery = 2_000.0
    st.teo_entries[0].capex_nre = 10_000.0
    st.teo_entries[0].capex_integration = 4_000.0
    st.teo_entries[0].capex_training = 2_000.0  # K_full = 38,000 $ = 19,000,000 ₸
    st.teo_entries[0].opex_maintenance = 4_000.0  # C_god = 4,000 $ = 2,000,000 ₸
    st.teo_entries[0].annual_benefit = 24_000.0
    st.teo_entries[0].salvage_value = 2_000.0
    res_usd = compute_study_analytics(st)
    f10_usd = {f["variant_id"]: f for f in res_usd["teo"]["finalists"]}[10]
    dc = f10_usd["dual_currency"]
    assert dc["exchange_rate_kzt"] == pytest.approx(500.0)
    assert dc["usd"]["capex_effective"] == pytest.approx(38_000.0)
    assert dc["kzt"]["capex_effective"] == pytest.approx(19_000_000.0)
    assert dc["kzt"]["chdd"] == pytest.approx(dc["usd"]["chdd"] * 500.0, abs=3.0)
    assert f10_usd["vnd_pct"] == pytest.approx(f10["vnd_pct"], abs=0.05)




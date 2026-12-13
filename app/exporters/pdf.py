from __future__ import annotations

import json
import math
import shutil
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import typst

from app.engine.analytics import format_num_short
from app.exporters.base import (
    BaseExporter,
    ExportArtifact,
    ExportOptions,
    build_safe_filenames,
    resolve_export_columns,
)

BASE_DIR = Path(__file__).resolve().parent.parent.parent
FONTS_DIR = BASE_DIR / "assets" / "fonts"
TEMPLATE_PATH = BASE_DIR / "assets" / "templates" / "report.typ"
GOST_TEMPLATE_PATH = BASE_DIR / "assets" / "templates" / "report_gost.typ"

FUNDING_LABELS = {
    "sgd_1pct": "Отчисления недропользователей 1% СГД (КБК 401103)",
    "own": "Собственные средства предприятия",
    "science_fund": "Грант коммерциализации РННТД (АО «Фонд науки»)",
    "samruk": "Инновационная программа (стандарт АО «ФНБ «Самрук-Казына»)",
}


def _clean_str(val: Any) -> str:
    if val is None:
        return "—"
    s = str(val).strip()
    return s if s else "—"


def _fmt_money(val: float | int | None, currency: str) -> str:
    if val is None or not math.isfinite(float(val)):
        return "—"
    fval = float(val)
    formatted = f"{fval:,.2f}".replace(",", " ")
    return f"{formatted} {currency}"


def _fmt_cell_val(val: Any, col: dict[str, Any]) -> str:
    if col["data_type"] == "text":
        return _clean_str(val)
    if val is None or isinstance(val, bool):
        return "—"
    try:
        fv = float(val)
        if not math.isfinite(fv):
            return "—"
    except (TypeError, ValueError):
        return "—"
    num_s = format_num_short(fv)
    u = (col.get("unit") or "").strip()
    if u and u != "—":
        return f"{num_s} {u}"
    return num_s


def _extract_link_info(raw_url: str | None) -> tuple[str, str]:
    """Returns (display_domain_or_dash, valid_http_url_or_empty)."""
    if not raw_url or not raw_url.strip():
        return ("—", "")
    u = raw_url.strip()
    try:
        parsed = urlparse(u)
        if parsed.scheme in ("http", "https") and parsed.netloc:
            host = parsed.netloc
            if host.startswith("www."):
                host = host[4:]
            return (host[:28], u)
    except Exception:
        pass
    return (u[:28] + ("…" if len(u) > 28 else ""), "")


def _cell(
    text: Any,
    status: str = "normal",
    align: str = "left",
    bold: bool = False,
    url: str = "",
) -> dict[str, Any]:
    return {
        "text": _clean_str(text),
        "status": status,
        "align": align,
        "bold": bold,
        "url": url,
    }


class PdfExporter(BaseExporter):
    extension = "pdf"
    media_type = "application/pdf"

    def export(self, analytics: dict[str, Any], options: ExportOptions) -> ExportArtifact:
        is_gost = analytics["study"].get("methodology", "gost_kz") != "incose"
        active_tpl = GOST_TEMPLATE_PATH if is_gost else TEMPLATE_PATH
        if not active_tpl.exists():
            raise RuntimeError(f"Не найден шаблон Typst: {active_tpl}")
        if not FONTS_DIR.exists():
            raise RuntimeError(f"Не найдена папка встроенных шрифтов: {FONTS_DIR}")

        exp_cols, _ = resolve_export_columns(
            analytics["columns"], options.selected_keys, options.auto_include_dependencies
        )

        # Orientation & adaptive font sizing (Section 5.2 item 3)
        dyn_count = len(exp_cols)
        if options.pdf_orientation == "landscape":
            landscape = True
        elif options.pdf_orientation == "portrait":
            landscape = False
        else:
            # Auto: switch to A4 Landscape when > 6 columns selected
            landscape = dyn_count > 6 or (
                options.scope == "full" and len(analytics["trade_study"]["scoring_columns"]) > 4
            )

        if dyn_count > 8:
            table_font_pt = 7.5
            base_font_pt = 8.5
        elif dyn_count > 5:
            table_font_pt = 8.0
            base_font_pt = 9.0
        else:
            table_font_pt = 8.8
            base_font_pt = 9.2

        payload = self._build_template_payload(
            analytics=analytics,
            exp_cols=exp_cols,
            scope=options.scope,
            landscape=landscape,
            base_font_pt=base_font_pt,
            table_font_pt=table_font_pt,
        )

        with tempfile.TemporaryDirectory(prefix="rd_typst_") as tmpdir:
            tmp_path = Path(tmpdir)
            tpl_copy = tmp_path / "report.typ"
            data_file = tmp_path / "data.json"
            shutil.copyfile(active_tpl, tpl_copy)
            data_file.write_text(
                json.dumps(payload, ensure_ascii=False, indent=None),
                encoding="utf-8",
            )

            pdf_bytes = typst.compile(
                str(tpl_copy),
                root=str(tmp_path),
                font_paths=[str(FONTS_DIR)],
                ignore_system_fonts=True,
            )

        if not isinstance(pdf_bytes, (bytes, bytearray)) or len(pdf_bytes) < 64:
            raise RuntimeError("Компилятор Typst вернул пустой результат")
        if not bytes(pdf_bytes).startswith(b"%PDF-"):
            raise RuntimeError("Сформированный файл не имеет валидной сигнатуры %PDF-")

        if options.scope == "variants":
            suffix = "Ведомость_вариантов_ГОСТ" if is_gost else "База_вариантов"
        else:
            suffix = "Отчёт_НИОКР_ГОСТ_7_32" if is_gost else "Инженерный_отчёт"
        ascii_name, utf8_name = build_safe_filenames(
            analytics["study"]["title"], suffix, self.extension
        )
        return ExportArtifact(
            content=bytes(pdf_bytes),
            media_type=self.media_type,
            filename_ascii=ascii_name,
            filename_utf8=utf8_name,
        )

    def _build_template_payload(
        self,
        analytics: dict[str, Any],
        exp_cols: list[dict[str, Any]],
        scope: str,
        landscape: bool,
        base_font_pt: float,
        table_font_pt: float,
    ) -> dict[str, Any]:
        st = analytics["study"]
        is_gost = st.get("methodology", "gost_kz") != "incose"
        trl_hdr = "УГТ" if is_gost else "TRL"
        cur = st["currency"]
        ts = analytics["trade_study"]

        # 1. Criteria schema rows
        criteria_rows: list[dict[str, Any]] = []
        for col in analytics["columns"]:
            op = col["limit_op"] or "none"
            u = (col.get("unit") or "").strip()
            u_suf = f" {u}" if u and u != "—" else ""
            if op == "<=" and col["limit_max"] is not None:
                lim_str = f"≤ {format_num_short(col['limit_max'])}{u_suf}"
            elif op == ">=" and col["limit_min"] is not None:
                lim_str = f"≥ {format_num_short(col['limit_min'])}{u_suf}"
            elif op == "between" and col["limit_min"] is not None and col["limit_max"] is not None:
                lim_str = f"[{format_num_short(col['limit_min'])}; {format_num_short(col['limit_max'])}]{u_suf}"
            else:
                lim_str = "—"

            is_sc = bool(col["is_scoring"] and col["data_type"] in ("number", "formula"))
            dir_str = (
                ("Больше ↑" if col["score_direction"] == "max" else "Меньше ↓")
                if is_sc
                else "—"
            )
            criteria_rows.append(
                {
                    "key": col["key"],
                    "label": col["label"],
                    "data_type": col["data_type"],
                    "unit": _clean_str(col["unit"]),
                    "formula": _clean_str(col["formula_expr"]),
                    "limit_str": lim_str,
                    "buffer_str": f"{format_num_short(col['warn_margin_pct'])}%" if op != "none" else "—",
                    "is_scoring": is_sc,
                    "direction_str": dir_str,
                    "weight_str": f"{format_num_short(col['weight_pct'])}%" if is_sc else "—",
                }
            )

        weight_warning = ""
        if not ts["weights_valid"] and ts["scoring_columns"]:
            weight_warning = (
                f"Сумма заданных весов составляет {ts['raw_weight_sum']}% (≠ 100%). "
                "При расчёте итогового балла применена автоматическая пропорциональная нормализация весов."
            )

        # 2. Trade Study table chunks (max 7 criteria per chunk so total cols <= 11)
        sc_cols = ts["scoring_columns"]
        ts_chunks: list[dict[str, Any]] = []
        max_sc_per_chunk = 7 if landscape else 5
        sc_slices = (
            [sc_cols[i : i + max_sc_per_chunk] for i in range(0, len(sc_cols), max_sc_per_chunk)]
            if sc_cols
            else [[]]
        )
        col_by_key = {c["key"]: c for c in analytics["columns"]}

        for c_idx, sc_slice in enumerate(sc_slices, start=1):
            headers = [
                {"title": "Место", "align": "center"},
                {"title": "Наименование образца" if is_gost else "Кандидат", "align": "left"},
                {"title": trl_hdr, "align": "center"},
                {
                    "title": "Тех. уровень К_ту" if is_gost else "Балл (0–100)",
                    "align": "right",
                },
            ]
            col_widths = ["auto", "flex", "auto", "auto"]
            for sc in sc_slice:
                arrow = "↑" if sc["score_direction"] == "max" else "↓"
                headers.append(
                    {
                        "title": f"{sc['label']} {arrow} ({sc['normalized_weight_pct']}%)",
                        "align": "right",
                    }
                )
                col_widths.append("auto")

            rows = []
            for item in ts["ranking"]:
                is_top = bool(item["is_top3"])
                name_disp = (
                    f"{item['name']} [Базовый образец]"
                    if (is_gost and item.get("is_baseline"))
                    else item["name"]
                )
                score_disp = (
                    f"{item['k_tu']:.3f} ({item['gost_verdict']})"
                    if is_gost
                    else f"{item['total_score']:.2f}"
                )
                row_cells = [
                    _cell(f"#{item['rank']}", status="kpi" if is_top else "normal", align="center", bold=True),
                    _cell(name_disp, bold=is_top),
                    _cell(item["trl"], align="center"),
                    _cell(score_disp, status="kpi" if is_top else "normal", align="right", bold=True),
                ]
                for sc in sc_slice:
                    k = sc["key"]
                    raw_v = item["values"].get(k)
                    norm_v = item["norm_scores"].get(k, 0.0)
                    if raw_v is None:
                        row_cells.append(_cell("Нет данных (0.00)", status="warning", align="right"))
                    else:
                        v_disp = _fmt_cell_val(raw_v, col_by_key[k])
                        tag_prefix = "q=" if is_gost else ""
                        row_cells.append(_cell(f"{v_disp} [{tag_prefix}{norm_v:.2f}]", align="right"))
                rows.append(row_cells)

            ts_chunks.append(
                {
                    "subtitle": f"Критерии оценки — блок {c_idx} из {len(sc_slices)}",
                    "headers": headers,
                    "col_widths": col_widths,
                    "rows": rows,
                }
            )

        # 3. TEO matrix
        teo = analytics["teo"]
        finalists = teo["finalists"]
        r_pct_str = format_num_short(teo.get("discount_rate_pct", 16.0 if is_gost else 12.0))
        teo_rows: list[dict[str, Any]] = []
        if finalists and is_gost:
            min_z_pr = min(f["z_pr"] for f in finalists)
            max_chdd_ugt = max(f["chdd_ugt"] for f in finalists)
            cit_s = format_num_short(teo.get("cit_rate_pct", 20.0))
            vat_s = format_num_short(teo.get("vat_rate_pct", 16.0))

            def add_g_sec(title: str) -> None:
                teo_rows.append(
                    {
                        "label": title,
                        "row_status": "section",
                        "bold": True,
                        "values": [_cell("", status="section") for _ in finalists],
                    }
                )

            def _fmt_dual(f_item: dict[str, Any], fld: str) -> str:
                dc = f_item.get("dual_currency")
                if not dc:
                    return _fmt_money(f_item[fld], cur)
                u_str = _fmt_money(dc["usd"][fld], "$")
                k_val = float(dc["kzt"][fld])
                k_str = f"{k_val:,.0f}".replace(",", " ") + " ₸"
                return f"{k_str} ({u_str})" if cur == "₸" else f"{u_str} ({k_str})"

            def add_g_money(
                label: str,
                field: str,
                row_status: str = "normal",
                bold: bool = False,
                dual: bool = False,
            ) -> None:
                teo_rows.append(
                    {
                        "label": label,
                        "row_status": row_status,
                        "bold": bold,
                        "values": [
                            _cell(
                                _fmt_dual(f, field) if dual else _fmt_money(f[field], cur),
                                status=row_status,
                                align="right",
                                bold=bold,
                            )
                            for f in finalists
                        ],
                    }
                )

            teo_rows.append(
                {
                    "label": "Комплексный показатель тех. уровня К_ту (ГОСТ 2.116)",
                    "row_status": "kpi",
                    "bold": True,
                    "values": [
                        _cell(f"{f['k_tu']:.3f}", status="kpi", align="right", bold=True)
                        for f in finalists
                    ],
                }
            )
            add_g_sec("1. Капитальные вложения и смета НИОКР (КВ, без НДС)")
            add_g_money("Приобретение оборудования, комплектующих и лицензий", "capex_purchase")
            add_g_money("Доставка, таможенная очистка ЕАЭС и логистика", "capex_delivery")
            add_g_money("Смета ОКР / НИР (разработка РКД литеры «О», испытания ПМИ)", "capex_nre")
            add_g_money("Строительно-монтажные и пусконаладочные работы (СМР и ПНР)", "capex_integration")
            add_g_money("Подготовка и аттестация персонала", "capex_training")
            add_g_money("Сумма КВ и НИОКР (без НДС), $ / ₸", "capex_total", bold=True, dual=True)
            add_g_money(
                f"Входной НДС РК ({vat_s}%) — {'в зачёт' if teo.get('vat_recoverable', True) else 'включается в КВ'}",
                "vat_amount",
                dual=True,
            )
            add_g_money("Полные капитальные вложения (K_полн), $ / ₸", "capex_effective", row_status="kpi", bold=True, dual=True)

            add_g_sec("2. Годовые эксплуатационные издержки (C_год)")
            add_g_money("Техническое обслуживание, регламентный сервис и ремонт", "opex_maintenance")
            add_g_money("Расходные материалы и восполнение ЗИП", "opex_consumables")
            add_g_money("Сопровождение ПО и продление лицензий", "opex_licenses")
            add_g_money("Затраты на энергоносители / электроэнергию", "opex_energy")
            add_g_money("Итого эксплуатационные издержки (C_год), $ / ₸", "opex_yearly", bold=True, dual=True)

            add_g_sec("3. Годовой эффект, внутристрановая ценность (ВЦ РК) и УГТ")
            add_g_money("Валовой годовой экономический эффект", "annual_benefit")
            add_g_money("Ликвидационная стоимость (или «−» вывод из эксплуатации)", "salvage_value")
            teo_rows.append(
                {
                    "label": "Доля внутристрановой ценности (ВЦ / СТ-KZ)",
                    "row_status": "normal",
                    "bold": True,
                    "values": [
                        _cell(f"{format_num_short(f['local_content_pct'])}%", align="right", bold=True)
                        for f in finalists
                    ],
                }
            )
            teo_rows.append(
                {
                    "label": "Вероятность успешного внедрения по УГТ (PoS)",
                    "row_status": "normal",
                    "bold": False,
                    "values": [
                        _cell(f"{format_num_short(f['pos_pct'])}%", align="right")
                        for f in finalists
                    ],
                }
            )

            add_g_sec(f"4. Отраслевые показатели ГОСТ 2.116 и приведённые затраты (E_н = {r_pct_str}%, в $ и ₸)")
            teo_rows.append(
                {
                    "label": "Приведённые годовые затраты по ГОСТ (З_пр = C_год + E_н·K_полн)",
                    "row_status": "kpi",
                    "bold": True,
                    "values": [
                        _cell(
                            _fmt_dual(f, "z_pr"),
                            status="ok" if len(finalists) > 1 and abs(f["z_pr"] - min_z_pr) < 0.01 else "kpi",
                            align="right",
                            bold=True,
                        )
                        for f in finalists
                    ],
                }
            )
            add_g_money(f"Дисконтированные затраты ЖЦ за {teo['horizon_years']} лет, $ / ₸", "pv_tco", bold=True, dual=True)
            teo_rows.append(
                {
                    "label": "Расчётный годовой экономический эффект НИОКР (Э_год)",
                    "row_status": "kpi",
                    "bold": True,
                    "values": [
                        _cell(
                            _fmt_dual(f, "econ_effect_yearly"),
                            status="violation" if f["econ_effect_yearly"] < 0 else "kpi",
                            align="right",
                            bold=True,
                        )
                        for f in finalists
                    ],
                }
            )
            teo_rows.append(
                {
                    "label": "Интегральный показатель качества по ГОСТ 2.116 (I_кач)",
                    "row_status": "kpi",
                    "bold": True,
                    "values": [
                        _cell(
                            f"{f['i_kach']:.3f}" if f.get("i_kach") is not None else "—",
                            status="kpi",
                            align="right",
                            bold=True,
                        )
                        for f in finalists
                    ],
                }
            )

            add_g_sec(f"5. Эффективность для РК после налогообложения (КПН {cit_s}%, N = {teo['horizon_years']} лет, в $ и ₸)")
            add_g_money("Налоговый щит НИОКР по НК РК (экономия по КПН)", "niokr_tax_shield", dual=True)
            add_g_money("Чистый годовой операционный поток после КПН", "net_effect_after_cit", bold=True, dual=True)
            teo_rows.append(
                {
                    "label": "ЧДД (Чистый дисконтированный доход после КПН), $ / ₸",
                    "row_status": "kpi",
                    "bold": True,
                    "values": [
                        _cell(
                            _fmt_dual(f, "chdd"),
                            status="violation" if f["chdd"] < 0 else "ok",
                            align="right",
                            bold=True,
                        )
                        for f in finalists
                    ],
                }
            )
            teo_rows.append(
                {
                    "label": "ЧДД с учётом риска УГТ (риск-скорректированный), $ / ₸",
                    "row_status": "kpi",
                    "bold": True,
                    "values": [
                        _cell(
                            _fmt_dual(f, "chdd_ugt"),
                            status=(
                                "violation"
                                if f["chdd_ugt"] < 0
                                else "ok"
                                if len(finalists) > 1 and abs(f["chdd_ugt"] - max_chdd_ugt) < 0.01
                                else "kpi"
                            ),
                            align="right",
                            bold=True,
                        )
                        for f in finalists
                    ],
                }
            )
            teo_rows.append(
                {
                    "label": "ВНД (Внутренняя норма доходности после КПН)",
                    "row_status": "kpi",
                    "bold": True,
                    "values": [
                        _cell(f["vnd_display"], status="kpi", align="right", bold=True)
                        for f in finalists
                    ],
                }
            )
            teo_rows.append(
                {
                    "label": "ИД (Индекс доходности инвестиций)",
                    "row_status": "kpi",
                    "bold": True,
                    "values": [
                        _cell(
                            f["id_display"],
                            status="violation" if (f["id_index"] is not None and f["id_index"] < 1.0) else "kpi",
                            align="right",
                            bold=True,
                        )
                        for f in finalists
                    ],
                }
            )
            teo_rows.append(
                {
                    "label": "Срок окупаемости простой (Т_ок после КПН)",
                    "row_status": "normal",
                    "bold": True,
                    "values": [
                        _cell(f["tok_simple_display"], align="right", bold=True)
                        for f in finalists
                    ],
                }
            )
            teo_rows.append(
                {
                    "label": "Срок окупаемости дисконтированный (Т_ок.д)",
                    "row_status": "kpi",
                    "bold": True,
                    "values": [
                        _cell(f["tok_disc_display"], status="kpi", align="right", bold=True)
                        for f in finalists
                    ],
                }
            )
        elif finalists:
            min_pv_tco = min(f["pv_tco"] for f in finalists)
            max_rnpv = max(f["rnpv"] for f in finalists)

            def add_teo_section(title: str) -> None:
                teo_rows.append(
                    {
                        "label": title,
                        "row_status": "section",
                        "bold": True,
                        "values": [_cell("", status="section") for _ in finalists],
                    }
                )

            def add_teo_money_row(label: str, field: str, row_status: str = "normal", bold: bool = False) -> None:
                teo_rows.append(
                    {
                        "label": label,
                        "row_status": row_status,
                        "bold": bold,
                        "values": [
                            _cell(_fmt_money(f[field], cur), status=row_status, align="right", bold=bold)
                            for f in finalists
                        ],
                    }
                )

            teo_rows.append(
                {
                    "label": "Итоговый балл Trade Study (0–100)",
                    "row_status": "kpi",
                    "bold": True,
                    "values": [
                        _cell(f"{f['total_score']:.2f}", status="kpi", align="right", bold=True)
                        for f in finalists
                    ],
                }
            )
            add_teo_section("1. Единовременные капитальные и R&D-затраты (CAPEX + NRE)")
            add_teo_money_row("Закупка оборудования / базовых лицензий", "capex_purchase")
            add_teo_money_row("Доставка, таможня и логистика", "capex_delivery")
            add_teo_money_row("ОКР / NRE (разработка, портирование ПО, испытания)", "capex_nre")
            add_teo_money_row("Интеграция, монтаж и пусконаладка", "capex_integration")
            add_teo_money_row("Обучение персонала", "capex_training")
            add_teo_money_row("Итого CAPEX (включая NRE)", "capex_total", bold=True)

            add_teo_section("2. Операционные затраты в год (OPEX / год)")
            add_teo_money_row("Сервисное обслуживание и ремонт", "opex_maintenance")
            add_teo_money_row("Расходные материалы и ЗИП", "opex_consumables")
            add_teo_money_row("Подписки / продление ПО", "opex_licenses")
            add_teo_money_row("Энергозатраты", "opex_energy")
            add_teo_money_row("Итого OPEX в год", "opex_yearly", bold=True)

            add_teo_section("3. Эффект, завершение ЖЦ и вероятность тех. успеха R&D")
            add_teo_money_row("Ожидаемый валовой годовой эффект", "annual_benefit")
            add_teo_money_row("Остаточная стоимость (или «−» утилизация) в конце горизонта", "salvage_value")
            teo_rows.append(
                {
                    "label": "Вероятность технического успеха R&D (PoS)",
                    "row_status": "normal",
                    "bold": False,
                    "values": [
                        _cell(f"{format_num_short(f['pos_pct'])}%", align="right")
                        for f in finalists
                    ],
                }
            )

            add_teo_section(f"4. Затраты ЖЦ (LCC) и Cost-Effectiveness (INCOSE / NASA, r = {r_pct_str}%)")
            add_teo_money_row(f"TCO номинальный за {teo['horizon_years']} лет", "tco", bold=True)
            teo_rows.append(
                {
                    "label": f"Дисконтированный TCO (PV LCC при r = {r_pct_str}%)",
                    "row_status": "kpi",
                    "bold": True,
                    "values": [
                        _cell(
                            _fmt_money(f["pv_tco"], cur),
                            status=(
                                "ok"
                                if len(finalists) > 1 and abs(f["pv_tco"] - min_pv_tco) < 0.01
                                else "kpi"
                            ),
                            align="right",
                            bold=True,
                        )
                        for f in finalists
                    ],
                }
            )
            add_teo_money_row("Эквивалентные годовые затраты владения (EAC)", "eac", bold=True)
            teo_rows.append(
                {
                    "label": "Цена 1 балла тех. качества (PV TCO / Балл)",
                    "row_status": "kpi",
                    "bold": True,
                    "values": [
                        _cell(
                            f"{_fmt_money(f['cost_per_score'], cur)}/балл"
                            if f["cost_per_score"] is not None
                            else "—",
                            status="kpi",
                            align="right",
                            bold=True,
                        )
                        for f in finalists
                    ],
                }
            )
            teo_rows.append(
                {
                    "label": "Статус Cost-Effectiveness (граница Парето)",
                    "row_status": "normal",
                    "bold": True,
                    "values": [
                        _cell(
                            f["pareto_label"],
                            status="ok" if f["is_pareto_optimal"] else "warning",
                            align="right",
                            bold=True,
                        )
                        for f in finalists
                    ],
                }
            )

            add_teo_section(f"5. Инвестиционная эффективность (DCF за {teo['horizon_years']} лет при r = {r_pct_str}%)")
            teo_rows.append(
                {
                    "label": "Чистый годовой поток (E_net = Эффект − OPEX)",
                    "row_status": "normal",
                    "bold": True,
                    "values": [
                        _cell(
                            _fmt_money(f["net_annual_effect"], cur),
                            status="violation" if f["net_annual_effect"] <= 0 else "normal",
                            align="right",
                            bold=True,
                        )
                        for f in finalists
                    ],
                }
            )
            teo_rows.append(
                {
                    "label": "NPV (Чистая приведённая стоимость)",
                    "row_status": "kpi",
                    "bold": True,
                    "values": [
                        _cell(
                            _fmt_money(f["npv"], cur),
                            status="violation" if f["npv"] < 0 else "ok",
                            align="right",
                            bold=True,
                        )
                        for f in finalists
                    ],
                }
            )
            teo_rows.append(
                {
                    "label": "rNPV (Риск-скорректированный NPV с учётом PoS%)",
                    "row_status": "kpi",
                    "bold": True,
                    "values": [
                        _cell(
                            _fmt_money(f["rnpv"], cur),
                            status=(
                                "violation"
                                if f["rnpv"] < 0
                                else "ok"
                                if len(finalists) > 1 and abs(f["rnpv"] - max_rnpv) < 0.01
                                else "kpi"
                            ),
                            align="right",
                            bold=True,
                        )
                        for f in finalists
                    ],
                }
            )
            teo_rows.append(
                {
                    "label": "IRR (Внутренняя норма доходности)",
                    "row_status": "kpi",
                    "bold": True,
                    "values": [
                        _cell(
                            f["irr_display"],
                            status=(
                                "warning"
                                if f["irr_pct"] is not None
                                and f["irr_pct"] < float(teo.get("discount_rate_pct", 12.0))
                                else "kpi"
                            ),
                            align="right",
                            bold=True,
                        )
                        for f in finalists
                    ],
                }
            )
            teo_rows.append(
                {
                    "label": "PI (Индекс рентабельности инвестиций = PV_in / CAPEX)",
                    "row_status": "kpi",
                    "bold": True,
                    "values": [
                        _cell(
                            f["pi_display"],
                            status="violation" if (f["pi"] is not None and f["pi"] < 1.0) else "kpi",
                            align="right",
                            bold=True,
                        )
                        for f in finalists
                    ],
                }
            )
            teo_rows.append(
                {
                    "label": "Простой срок окупаемости (PP)",
                    "row_status": "normal",
                    "bold": True,
                    "values": [
                        _cell(
                            f["payback_display"],
                            status="warning" if f["payback_years"] is None else "normal",
                            align="right",
                            bold=True,
                        )
                        for f in finalists
                    ],
                }
            )
            teo_rows.append(
                {
                    "label": "Дисконтированный срок окупаемости (DPP)",
                    "row_status": "kpi",
                    "bold": True,
                    "values": [
                        _cell(
                            f["dpp_display"],
                            status="warning" if f["dpp_years"] is None else "kpi",
                            align="right",
                            bold=True,
                        )
                        for f in finalists
                    ],
                }
            )
            teo_rows.append(
                {
                    "label": f"ROI номинальный за {teo['horizon_years']} лет",
                    "row_status": "normal",
                    "bold": True,
                    "values": [
                        _cell(
                            f["roi_display"],
                            status="violation" if (f["roi_pct"] is not None and f["roi_pct"] < 0) else "normal",
                            align="right",
                            bold=True,
                        )
                        for f in finalists
                    ],
                }
            )

        # 4. Risks
        risk_rows = []
        for rk in analytics["risks"]:
            st_map = {"low": "ok", "medium": "warning", "high": "violation"}
            risk_rows.append(
                {
                    "variant_name": _clean_str(rk["variant_name"]),
                    "description": _clean_str(rk["description"]),
                    "probability": str(rk["probability"]),
                    "impact": str(rk["impact"]),
                    "risk_index": str(rk["risk_index"]),
                    "status": st_map.get(rk["severity"], "normal"),
                    "mitigation": _clean_str(rk["mitigation"]),
                }
            )

        # 5. Variants database chunks (guarantees <= 11 columns per chunk even on 20+ columns!)
        variants = analytics["variants"]
        variants_chunks: list[dict[str, Any]] = []
        if variants:
            # Base fixed columns: №, Вариант, Производитель, TRL, Статус = 5 cols (+ URL on last chunk = max 6 fixed)
            # So max dynamic cols per chunk = 5 (portrait) or 6 (landscape) => total columns never exceeds 11!
            max_dyn = 6 if landscape else 4
            if exp_cols:
                dyn_slices = [
                    exp_cols[i : i + max_dyn] for i in range(0, len(exp_cols), max_dyn)
                ]
            else:
                dyn_slices = [[]]

            for ch_idx, col_slice in enumerate(dyn_slices, start=1):
                is_last_chunk = ch_idx == len(dyn_slices)
                headers = [
                    {"title": "№", "align": "center"},
                    {"title": "Вариант", "align": "left"},
                ]
                widths = ["auto", "wide"]
                if ch_idx == 1:
                    headers.extend(
                        [
                            {"title": "Производитель", "align": "left"},
                            {"title": trl_hdr, "align": "center"},
                            {"title": "Статус", "align": "center"},
                        ]
                    )
                    widths.extend(["flex", "auto", "auto"])

                for col in col_slice:
                    u = (col.get("unit") or "").strip()
                    h_t = f"{col['label']}, {u}" if u and u != "—" else col["label"]
                    headers.append(
                        {
                            "title": h_t,
                            "align": "left" if col["data_type"] == "text" else "right",
                        }
                    )
                    widths.append("flex" if col["data_type"] == "text" else "auto")

                if is_last_chunk:
                    headers.append({"title": "Источник", "align": "left"})
                    widths.append("auto")

                rows = []
                for v_i, var in enumerate(variants, start=1):
                    r_cells = [
                        _cell(v_i, align="center"),
                        _cell(var["name"], bold=True),
                    ]
                    if ch_idx == 1:
                        ds = var["deal_status"]
                        if ds == "rejected":
                            st_lbl, st_code = "Отсеян", "violation"
                        elif ds == "warning":
                            st_lbl, st_code = "Буфер", "warning"
                        else:
                            st_lbl, st_code = "Проходит", "ok"
                        r_cells.extend(
                            [
                                _cell(var["vendor"]),
                                _cell(var["trl"], align="center"),
                                _cell(st_lbl, status=st_code, align="center", bold=True),
                            ]
                        )

                    for col in col_slice:
                        k = col["key"]
                        c_st = var["cell_status"].get(k, "normal")
                        if c_st == "normal" and col["data_type"] == "formula":
                            c_st = "formula"
                        r_cells.append(
                            _cell(
                                _fmt_cell_val(var["values"].get(k), col),
                                status=c_st,
                                align="left" if col["data_type"] == "text" else "right",
                            )
                        )

                    if is_last_chunk:
                        dom, link_url = _extract_link_info(var["source_url"])
                        r_cells.append(_cell(dom, url=link_url))

                    rows.append(r_cells)

                variants_chunks.append(
                    {
                        "subtitle": f"Характеристики вариантов — секция {ch_idx} из {len(dyn_slices)}",
                        "headers": headers,
                        "col_widths": widths,
                        "rows": rows,
                    }
                )

        # 6. Rejected audit trail
        rejected_rows = [
            {
                "idx": str(i),
                "name": _clean_str(v["name"]),
                "vendor": _clean_str(v["vendor"]),
                "trl": _clean_str(v["trl"]),
                "reasons": _clean_str(v["rejection_summary"]),
            }
            for i, v in enumerate(analytics["rejected_variants"], start=1)
        ]

        fx_rate_s = format_num_short(st.get("exchange_rate_kzt", 500.0))
        if ts["ranking"]:
            top_cand = ts["ranking"][0]
            top_teo = next((f for f in finalists if f["variant_id"] == top_cand["variant_id"]), None)
            if top_teo:
                dc_top = top_teo["dual_currency"]
                chdd_usd_s = _fmt_money(dc_top["usd"]["chdd"], "$")
                chdd_kzt_s = f"{dc_top['kzt']['chdd']:,.0f}".replace(",", " ") + " ₸"
                leader_summary = (
                    f"Наивысший технический уровень показал вариант «{top_cand['name']}» "
                    f"(К_ту = {top_cand['k_tu']:.3f}, I_кач = {top_teo['i_kach'] if top_teo.get('i_kach') is not None else '—'}, "
                    f"ЧДД после КПН = {chdd_usd_s} / {chdd_kzt_s} при курсе {fx_rate_s} ₸/$, "
                    f"ВЦ = {format_num_short(top_teo['local_content_pct'])}%)."
                )
            else:
                leader_summary = (
                    f"Наивысший технический уровень показал вариант «{top_cand['name']}» "
                    f"(К_ту = {top_cand['k_tu']:.3f} — {top_cand['gost_verdict']})."
                )
        else:
            leader_summary = "Среди рассмотренных вариантов нет образцов, удовлетворяющих всем ограничениям ТЗ."

        vat_mode_s = "в зачёт" if teo.get("vat_recoverable", True) else "включается в КВ"
        shield_s = "льгота НИОКР НК РК активна" if teo.get("niokr_tax_incentive", True) else "без доп. льготы НИОКР"
        tax_summary = (
            f"Бивалютный ($ + ₸ по {fx_rate_s} ₸/$), "
            f"КПН {format_num_short(st.get('cit_rate_pct', 20.0))}%, "
            f"НДС {format_num_short(st.get('vat_rate_pct', 16.0))}% ({vat_mode_s}), {shield_s}"
        )

        return {
            "scope": scope,
            "current_year": str(datetime.now().year),
            "report_subtitle": (
                "ИНЖЕНЕРНЫЙ ОТЧЁТ: TRADE STUDY И ТЭО"
                if scope == "full"
                else "ВЕДОМОСТЬ СРАВНЕНИЯ ВАРИАНТОВ ИСПОЛНЕНИЯ"
            ),
            "generated_at": datetime.now().strftime("%d.%m.%Y %H:%M"),
            "page": {
                "landscape": landscape,
                "base_font_pt": base_font_pt,
                "table_font_pt": table_font_pt,
            },
            "study": {
                "title": _clean_str(st["title"]),
                "goal": _clean_str(st["goal"]),
                "author": _clean_str(st["author"]),
                "org_name": _clean_str(st.get("org_name") or "Предприятие-исполнитель НИОКР (РК)"),
                "topic_code": _clean_str(st.get("topic_code") or "ТЗ-НИОКР"),
                "udk_code": _clean_str(st.get("udk_code") or "УДК 001.891 / МРНТИ"),
                "approver_info": _clean_str(st.get("approver_info") or "Технический директор _______________"),
                "funding_label": FUNDING_LABELS.get(st.get("funding_source") or "own", "Собственные средства"),
                "currency": _clean_str(st["currency"]),
                "exchange_rate_kzt": fx_rate_s,
                "horizon_years": str(st["horizon_years"]),
                "discount_rate_pct": format_num_short(st.get("discount_rate_pct", 16.0 if is_gost else 12.0)),
            },
            "gost": {
                "columns_count": str(len(analytics["columns"])),
                "baseline_name": _clean_str(ts.get("baseline", {}).get("name")),
                "leader_summary": leader_summary,
                "tax_summary": tax_summary,
            },
            "summary": {
                "total_variants": str(analytics["summary"]["total_variants"]),
                "passed_count": str(analytics["summary"]["passed_count"]),
                "warning_count": str(analytics["summary"]["warning_count"]),
                "rejected_count": str(analytics["summary"]["rejected_count"]),
            },
            "weight_warning": weight_warning,
            "criteria_rows": criteria_rows,
            "trade_study": {
                "rows": ts["ranking"],
                "chunks": ts_chunks,
            },
            "teo": {
                "has_finalists": len(finalists) > 0,
                "finalist_headers": [f"#{f['rank']} {f['name']}" for f in finalists],
                "rows": teo_rows,
            },
            "risks": risk_rows,
            "variants_chunks": variants_chunks,
            "rejected": rejected_rows,
        }

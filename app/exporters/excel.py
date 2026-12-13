from __future__ import annotations

import io
import math
import re
import zipfile
from typing import Any

import xlsxwriter
from xlsxwriter.utility import xl_col_to_name, xl_rowcol_to_cell

from app.engine.formulas import compile_to_excel_formula
from app.exporters.base import (
    BaseExporter,
    ExportArtifact,
    ExportOptions,
    build_safe_filenames,
    resolve_export_columns,
)

INVALID_SHEET_CHARS_RE = re.compile(r"[\\/?*\[\]:]+")


def sanitize_sheet_name(raw_name: str, used_lower: set[str]) -> str:
    cleaned = INVALID_SHEET_CHARS_RE.sub("_", (raw_name or "Sheet")).strip(" '")
    if not cleaned:
        cleaned = "Sheet"
    base = cleaned[:31]
    candidate = base
    idx = 2
    while candidate.lower() in used_lower:
        suffix = f"_{idx}"
        candidate = f"{base[: 31 - len(suffix)]}{suffix}"
        idx += 1
    used_lower.add(candidate.lower())
    return candidate


def sanitize_excel_unit(unit: str | None) -> str:
    if not unit:
        return ""
    u = unit.replace('"', "").replace("\n", " ").replace("\r", " ").strip()
    if u in ("", "—", "-"):
        return ""
    return u[:16]


def build_unit_num_format(unit: str | None, values: list[Any]) -> str:
    clean_u = sanitize_excel_unit(unit)
    non_null = [
        float(v)
        for v in values
        if v is not None and not isinstance(v, bool) and math.isfinite(float(v))
    ]
    all_int = bool(non_null) and all(v.is_integer() for v in non_null)
    base_fmt = "#,##0" if all_int else "#,##0.00"
    if clean_u:
        return f'{base_fmt}" {clean_u}"'
    return base_fmt


class ColumnWidthTracker:
    """Tracks cell text lengths per column to guarantee no '###' overflow."""

    def __init__(self) -> None:
        self._widths: dict[int, int] = {}

    def record(self, col: int, text: Any, extra: int = 0) -> None:
        if text is None:
            return
        s = str(text)
        max_line = max((len(line) for line in s.splitlines()), default=0) + extra
        if max_line > self._widths.get(col, 0):
            self._widths[col] = max_line

    def apply(self, ws: Any, min_w: int = 11, max_w: int = 45) -> None:
        for col, length in self._widths.items():
            width = max(min_w, min(max_w, length + 4))
            ws.set_column(col, col, width)


def _is_valid_num(val: Any) -> bool:
    if val is None or isinstance(val, bool):
        return False
    try:
        return math.isfinite(float(val))
    except (TypeError, ValueError):
        return False


class ExcelExporter(BaseExporter):
    extension = "xlsx"
    media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

    def export(self, analytics: dict[str, Any], options: ExportOptions) -> ExportArtifact:
        buf = io.BytesIO()
        wb = xlsxwriter.Workbook(
            buf,
            {
                "in_memory": True,
                "nan_inf_to_errors": True,
                "strings_to_formulas": False,
                "strings_to_urls": False,
            },
        )

        fmts = self._create_formats(wb, analytics["study"]["currency"])
        used_sheets: set[str] = set()

        all_cols = analytics["columns"]
        exp_cols, fallback_f_keys = resolve_export_columns(
            all_cols, options.selected_keys, options.auto_include_dependencies
        )
        is_gost = analytics["study"].get("methodology", "gost_kz") != "incose"

        if options.scope == "variants":
            s_variants = sanitize_sheet_name(
                "Ведомость_вариантов" if is_gost else "База_вариантов", used_sheets
            )
            self._write_variants_sheet(
                wb=wb,
                sheet_name=s_variants,
                analytics=analytics,
                exp_cols=exp_cols,
                fallback_f_keys=fallback_f_keys,
                fmts=fmts,
            )
            suffix = "Ведомость_вариантов_ГОСТ" if is_gost else "База_вариантов"
        elif is_gost:
            s_passport = sanitize_sheet_name("1_Паспорт_НИОКР", used_sheets)
            s_variants = sanitize_sheet_name("2_База_вариантов", used_sheets)
            s_trade = sanitize_sheet_name("3_Карта_тех_уровня", used_sheets)
            s_teo = sanitize_sheet_name("4_Смета_и_ТЭО_РК", used_sheets)
            s_rejected = sanitize_sheet_name("5_Протокол_отсева", used_sheets)

            passport_refs = self._write_gost_passport_sheet(
                wb=wb,
                sheet_name=s_passport,
                analytics=analytics,
                fmts=fmts,
            )
            variant_cell_refs = self._write_variants_sheet(
                wb=wb,
                sheet_name=s_variants,
                analytics=analytics,
                exp_cols=exp_cols,
                fallback_f_keys=fallback_f_keys,
                fmts=fmts,
            )
            ktu_refs = self._write_gost_qualimetry_sheet(
                wb=wb,
                sheet_name=s_trade,
                analytics=analytics,
                passport_refs=passport_refs,
                variant_cell_refs=variant_cell_refs,
                fmts=fmts,
            )
            self._write_gost_kz_teo_sheet(
                wb=wb,
                sheet_name=s_teo,
                analytics=analytics,
                passport_refs=passport_refs,
                ktu_refs=ktu_refs,
                fmts=fmts,
            )
            self._write_rejected_sheet(
                wb=wb,
                sheet_name=s_rejected,
                analytics=analytics,
                exp_cols=exp_cols,
                fmts=fmts,
            )
            suffix = "Пакет_НИОКР_ГОСТ_РК"
        else:
            s_passport = sanitize_sheet_name("1_Паспорт", used_sheets)
            s_variants = sanitize_sheet_name("2_База_вариантов", used_sheets)
            s_trade = sanitize_sheet_name("3_Trade_Study", used_sheets)
            s_teo = sanitize_sheet_name("4_ТЭО_и_Риски", used_sheets)
            s_rejected = sanitize_sheet_name("5_Отсеянные", used_sheets)

            passport_refs = self._write_passport_sheet(
                wb=wb,
                sheet_name=s_passport,
                analytics=analytics,
                fmts=fmts,
            )
            variant_cell_refs = self._write_variants_sheet(
                wb=wb,
                sheet_name=s_variants,
                analytics=analytics,
                exp_cols=exp_cols,
                fallback_f_keys=fallback_f_keys,
                fmts=fmts,
            )
            trade_score_refs = self._write_trade_study_sheet(
                wb=wb,
                sheet_name=s_trade,
                analytics=analytics,
                passport_refs=passport_refs,
                variant_cell_refs=variant_cell_refs,
                fmts=fmts,
            )
            self._write_teo_and_risks_sheet(
                wb=wb,
                sheet_name=s_teo,
                analytics=analytics,
                passport_refs=passport_refs,
                trade_score_refs=trade_score_refs,
                fmts=fmts,
            )
            self._write_rejected_sheet(
                wb=wb,
                sheet_name=s_rejected,
                analytics=analytics,
                exp_cols=exp_cols,
                fmts=fmts,
            )
            suffix = "Пакет_Trade_Study_ТЭО"

        wb.close()
        raw_bytes = buf.getvalue()
        if not raw_bytes or not zipfile.is_zipfile(io.BytesIO(raw_bytes)):
            raise RuntimeError("Сформированный XLSX-файл не прошёл проверку целостности ZIP/OOXML")

        ascii_name, utf8_name = build_safe_filenames(
            analytics["study"]["title"], suffix, self.extension
        )
        return ExportArtifact(
            content=raw_bytes,
            media_type=self.media_type,
            filename_ascii=ascii_name,
            filename_utf8=utf8_name,
        )

    def _create_formats(self, wb: xlsxwriter.Workbook, currency: str) -> dict[str, Any]:
        base = {"font_name": "DejaVu Sans", "font_size": 10, "valign": "vcenter"}
        clean_cur = sanitize_excel_unit(currency) or "$"
        money_num_fmt = f'#,##0.00" {clean_cur}"'

        return {
            "wb": wb,
            "base": base,
            "title": wb.add_format(
                {**base, "font_size": 13, "bold": True, "font_color": "#0F172A"}
            ),
            "section": wb.add_format(
                {
                    **base,
                    "bold": True,
                    "bg_color": "#E2E8F0",
                    "font_color": "#0F172A",
                    "border": 1,
                    "border_color": "#CBD5E1",
                }
            ),
            "th": wb.add_format(
                {
                    **base,
                    "bold": True,
                    "bg_color": "#1E293B",
                    "font_color": "#FFFFFF",
                    "border": 1,
                    "border_color": "#334155",
                    "text_wrap": True,
                    "align": "center",
                }
            ),
            "th_sub": wb.add_format(
                {
                    **base,
                    "font_size": 9,
                    "italic": True,
                    "bg_color": "#F1F5F9",
                    "font_color": "#334155",
                    "border": 1,
                    "border_color": "#CBD5E1",
                    "align": "center",
                }
            ),
            "label": wb.add_format(
                {
                    **base,
                    "bold": True,
                    "bg_color": "#F8FAFC",
                    "border": 1,
                    "border_color": "#CBD5E1",
                }
            ),
            "text": wb.add_format(
                {**base, "border": 1, "border_color": "#CBD5E1", "text_wrap": True}
            ),
            "text_center": wb.add_format(
                {**base, "border": 1, "border_color": "#CBD5E1", "align": "center"}
            ),
            "int": wb.add_format(
                {**base, "border": 1, "border_color": "#CBD5E1", "num_format": "#,##0"}
            ),
            "dec2": wb.add_format(
                {**base, "border": 1, "border_color": "#CBD5E1", "num_format": "#,##0.00"}
            ),
            "norm": wb.add_format(
                {**base, "border": 1, "border_color": "#CBD5E1", "num_format": "0.000"}
            ),
            "ratio_bold": wb.add_format(
                {
                    **base,
                    "bold": True,
                    "bg_color": "#EFF6FF",
                    "font_color": "#1E3A8A",
                    "border": 1,
                    "border_color": "#93C5FD",
                    "num_format": "0.00",
                }
            ),
            "score": wb.add_format(
                {
                    **base,
                    "bold": True,
                    "bg_color": "#EFF6FF",
                    "font_color": "#1E3A8A",
                    "border": 1,
                    "border_color": "#93C5FD",
                    "num_format": "0.00",
                }
            ),
            "pct_num": wb.add_format(
                {
                    **base,
                    "border": 1,
                    "border_color": "#CBD5E1",
                    "num_format": '0.0"%"',
                }
            ),
            "pct_bold": wb.add_format(
                {
                    **base,
                    "bold": True,
                    "bg_color": "#EFF6FF",
                    "font_color": "#1E3A8A",
                    "border": 1,
                    "border_color": "#93C5FD",
                    "num_format": '0.0"%"',
                }
            ),
            "years_bold": wb.add_format(
                {
                    **base,
                    "bold": True,
                    "bg_color": "#EFF6FF",
                    "font_color": "#1E3A8A",
                    "border": 1,
                    "border_color": "#93C5FD",
                    "num_format": '0.00" лет"',
                }
            ),
            "money": wb.add_format(
                {
                    **base,
                    "border": 1,
                    "border_color": "#CBD5E1",
                    "num_format": money_num_fmt,
                }
            ),
            "money_bold": wb.add_format(
                {
                    **base,
                    "bold": True,
                    "bg_color": "#F8FAFC",
                    "border": 1,
                    "border_color": "#94A3B8",
                    "num_format": money_num_fmt,
                }
            ),
            "money_kpi": wb.add_format(
                {
                    **base,
                    "bold": True,
                    "bg_color": "#EFF6FF",
                    "font_color": "#1E3A8A",
                    "border": 1,
                    "border_color": "#93C5FD",
                    "num_format": money_num_fmt,
                }
            ),
            "money_usd_kpi": wb.add_format(
                {
                    **base,
                    "bold": True,
                    "bg_color": "#EFF6FF",
                    "font_color": "#1E3A8A",
                    "border": 1,
                    "border_color": "#93C5FD",
                    "num_format": '#,##0.00" $"',
                }
            ),
            "money_kzt_kpi": wb.add_format(
                {
                    **base,
                    "bold": True,
                    "bg_color": "#F0FDFA",
                    "font_color": "#0F766E",
                    "border": 1,
                    "border_color": "#99F6E4",
                    "num_format": '#,##0.00" ₸"',
                }
            ),
            "cf_red": wb.add_format(
                {"bg_color": "#FEE2E2", "font_color": "#991B1B", "bold": True}
            ),
            "cf_yellow": wb.add_format(
                {"bg_color": "#FEF3C7", "font_color": "#92400E"}
            ),
            "cf_green": wb.add_format(
                {"bg_color": "#DCFCE7", "font_color": "#166534", "bold": True}
            ),
            "status_ok": wb.add_format(
                {
                    **base,
                    "border": 1,
                    "border_color": "#86EFAC",
                    "bg_color": "#DCFCE7",
                    "font_color": "#166534",
                    "bold": True,
                    "align": "center",
                }
            ),
            "status_warn": wb.add_format(
                {
                    **base,
                    "border": 1,
                    "border_color": "#FCD34D",
                    "bg_color": "#FEF3C7",
                    "font_color": "#92400E",
                    "bold": True,
                    "align": "center",
                }
            ),
            "status_bad": wb.add_format(
                {
                    **base,
                    "border": 1,
                    "border_color": "#FCA5A5",
                    "bg_color": "#FEE2E2",
                    "font_color": "#991B1B",
                    "bold": True,
                    "align": "center",
                }
            ),
        }

    def _make_col_format(
        self, fmts: dict[str, Any], num_fmt: str, is_formula: bool = False, violation: bool = False
    ) -> Any:
        wb = fmts["wb"]
        props: dict[str, Any] = {
            **fmts["base"],
            "border": 1,
            "border_color": "#CBD5E1",
            "num_format": num_fmt,
        }
        if violation:
            props["bg_color"] = "#FEE2E2"
            props["font_color"] = "#991B1B"
            props["bold"] = True
        elif is_formula:
            props["bg_color"] = "#F1F5F9"
            props["font_color"] = "#1E3A8A"
        return wb.add_format(props)

    def _write_passport_sheet(
        self,
        wb: xlsxwriter.Workbook,
        sheet_name: str,
        analytics: dict[str, Any],
        fmts: dict[str, Any],
    ) -> dict[str, Any]:
        ws = wb.add_worksheet(sheet_name)
        tracker = ColumnWidthTracker()
        st = analytics["study"]

        ws.write_string(0, 0, f"ПАСПОРТ R&D-ИССЛЕДОВАНИЯ: {st['title']}", fmts["title"])

        meta_rows = [
            ("Название исследования", st["title"], "str"),
            ("Автор / Подразделение", st["author"] or "—", "str"),
            ("Цель и граничные условия", st["goal"] or "—", "str"),
            ("Базовая валюта расчётов", st["currency"], "str"),
            ("Горизонт расчёта ТЭО (лет)", int(st["horizon_years"]), "int"),
            ("Ставка дисконтирования r (%)", float(st.get("discount_rate_pct", 12.0)), "pct"),
            ("Всего вариантов / Прошли / Отсеяно",
             f"{analytics['summary']['total_variants']} / {analytics['summary']['passed_count']} / {analytics['summary']['rejected_count']}",
             "str"),
        ]

        horizon_cell_ref = ""
        discount_cell_ref = ""
        for offset, (k_label, val, kind) in enumerate(meta_rows):
            r = 2 + offset
            ws.write_string(r, 0, k_label, fmts["label"])
            tracker.record(0, k_label)
            if kind == "int":
                ws.write_number(r, 1, int(val), fmts["int"])
                horizon_cell_ref = f"'{sheet_name}'!{xl_rowcol_to_cell(r, 1, row_abs=True, col_abs=True)}"
            elif kind == "pct":
                ws.write_number(r, 1, float(val), fmts["pct_num"])
                discount_cell_ref = f"'{sheet_name}'!{xl_rowcol_to_cell(r, 1, row_abs=True, col_abs=True)}"
            else:
                ws.write_string(r, 1, str(val), fmts["text"])
            tracker.record(1, val)

        # Schema & Criteria table
        start_r = 11
        ws.write_string(start_r - 1, 0, "Схема характеристик, жёстких отсекателей и критериев Trade Study", fmts["title"])
        headers = [
            "Ключ (key)",
            "Характеристика",
            "Тип",
            "Ед. изм.",
            "Формула",
            "Отсекатель",
            "Буфер %",
            "В рейтинге",
            "Оптимизация",
            "Вес (%)",
        ]
        for c_idx, h in enumerate(headers):
            ws.write_string(start_r, c_idx, h, fmts["th"])
            tracker.record(c_idx, h)

        weight_refs: dict[str, str] = {}
        cols = analytics["columns"]
        for idx, col in enumerate(cols):
            r = start_r + 1 + idx
            op = col["limit_op"] or "none"
            if op == "<=" and col["limit_max"] is not None:
                lim_text = f"<= {col['limit_max']}"
            elif op == ">=" and col["limit_min"] is not None:
                lim_text = f">= {col['limit_min']}"
            elif op == "between" and col["limit_min"] is not None and col["limit_max"] is not None:
                lim_text = f"[{col['limit_min']}; {col['limit_max']}]"
            else:
                lim_text = "нет"

            is_sc = bool(col["is_scoring"] and col["data_type"] in ("number", "formula"))
            dir_text = (
                "Больше — лучше"
                if col["score_direction"] == "max"
                else "Меньше — лучше"
            ) if is_sc else "—"
            w_val = float(col["weight_pct"] or 0.0) if is_sc else 0.0

            ws.write_string(r, 0, col["key"], fmts["text"])
            ws.write_string(r, 1, col["label"], fmts["text"])
            ws.write_string(r, 2, col["data_type"], fmts["text_center"])
            ws.write_string(r, 3, col["unit"] or "—", fmts["text_center"])
            ws.write_string(r, 4, col["formula_expr"] or "—", fmts["text"])
            ws.write_string(r, 5, lim_text, fmts["text_center"])
            ws.write_number(r, 6, float(col["warn_margin_pct"] or 0.0), fmts["pct_num"])
            ws.write_string(r, 7, "Да" if is_sc else "Нет", fmts["text_center"])
            ws.write_string(r, 8, dir_text, fmts["text_center"])
            ws.write_number(r, 9, w_val, fmts["pct_num"])

            if is_sc:
                weight_refs[col["key"]] = (
                    f"'{sheet_name}'!{xl_rowcol_to_cell(r, 9, row_abs=True, col_abs=True)}"
                )

            for c_i, v_s in enumerate(
                [col["key"], col["label"], col["data_type"], col["unit"], col["formula_expr"] or "—", lim_text, "10.0%", "Да", dir_text, "100.0%"]
            ):
                tracker.record(c_i, v_s)

        if cols:
            sum_r = start_r + 1 + len(cols)
            first_w = xl_rowcol_to_cell(start_r + 1, 9)
            last_w = xl_rowcol_to_cell(sum_r - 1, 9)
            ws.write_string(sum_r, 8, "Сумма весов:", fmts["label"])
            ws.write_formula(
                sum_r,
                9,
                f"=SUM({first_w}:{last_w})",
                fmts["pct_bold"],
                value=float(analytics["summary"]["raw_weight_sum"]),
            )

        tracker.apply(ws)


        return {
            "horizon_ref": horizon_cell_ref,
            "discount_ref": discount_cell_ref,
            "weight_refs": weight_refs,
        }

    def _write_variants_sheet(
        self,
        wb: xlsxwriter.Workbook,
        sheet_name: str,
        analytics: dict[str, Any],
        exp_cols: list[dict[str, Any]],
        fallback_f_keys: set[str],
        fmts: dict[str, Any],
    ) -> dict[tuple[int, str], str]:
        ws = wb.add_worksheet(sheet_name)
        tracker = ColumnWidthTracker()
        variants = analytics["variants"]

        ws.write_string(
            0, 0, f"БАЗА ВАРИАНТОВ — {analytics['study']['title']}", fmts["title"]
        )

        header_row = 2
        trl_col_name = "УГТ" if analytics["study"].get("methodology", "gost_kz") != "incose" else "TRL"
        sys_before = ["№", "Название варианта", "Производитель", trl_col_name, "Статус отсева"]
        sys_after = ["Источник (URL)", "Примечания"]

        col_offset = len(sys_before)
        dyn_col_index: dict[str, int] = {}
        dyn_num_fmt: dict[str, str] = {}
        dyn_cell_fmt: dict[str, Any] = {}

        for idx, h in enumerate(sys_before):
            ws.write_string(header_row, idx, h, fmts["th"])
            tracker.record(idx, h)

        for i, col in enumerate(exp_cols):
            c_idx = col_offset + i
            dyn_col_index[col["key"]] = c_idx
            u = sanitize_excel_unit(col["unit"])
            h_title = f"{col['label']} ({u})" if u else col["label"]
            ws.write_string(header_row, c_idx, h_title, fmts["th"])
            tracker.record(c_idx, h_title)

            if col["data_type"] in ("number", "formula"):
                col_vals = [v["values"].get(col["key"]) for v in variants]
                n_fmt = build_unit_num_format(col["unit"], col_vals)
                dyn_num_fmt[col["key"]] = n_fmt
                dyn_cell_fmt[col["key"]] = self._make_col_format(
                    fmts, n_fmt, is_formula=(col["data_type"] == "formula")
                )

        after_start = col_offset + len(exp_cols)
        for j, h in enumerate(sys_after):
            ws.write_string(header_row, after_start + j, h, fmts["th"])
            tracker.record(after_start + j, h)

        ws.set_row(header_row, 26)
        ws.freeze_panes(header_row + 1, 2)

        variant_cell_refs: dict[tuple[int, str], str] = {}

        for v_idx, var in enumerate(variants):
            r = header_row + 1 + v_idx
            ws.write_number(r, 0, v_idx + 1, fmts["int"])
            ws.write_string(r, 1, var["name"], fmts["text"])
            ws.write_string(r, 2, var["vendor"] or "—", fmts["text"])
            if _is_valid_num(var["trl"]):
                ws.write_number(r, 3, int(var["trl"]), fmts["int"])
            else:
                ws.write_blank(r, 3, None, fmts["int"])

            st = var["deal_status"]
            if st == "rejected":
                st_text = "Отсеян"
                st_fmt = fmts["status_bad"]
            elif st == "warning":
                st_text = "Буфер / Нет данных"
                st_fmt = fmts["status_warn"]
            else:
                st_text = "Проходит"
                st_fmt = fmts["status_ok"]
            ws.write_string(r, 4, st_text, st_fmt)

            tracker.record(0, v_idx + 1)
            tracker.record(1, var["name"])
            tracker.record(2, var["vendor"] or "—")
            tracker.record(3, "TRL 9")
            tracker.record(4, st_text)

            # Build row cell map for formula compiler (including built-in 'trl' at column 3)
            row_cell_map: dict[str, str] = {"trl": xl_rowcol_to_cell(r, 3)}
            for k, ci in dyn_col_index.items():
                row_cell_map[k] = xl_rowcol_to_cell(r, ci)

            for col in exp_cols:
                key = col["key"]
                c_idx = dyn_col_index[key]
                val = var["values"].get(key)
                variant_cell_refs[(var["id"], key)] = f"'{sheet_name}'!{xl_rowcol_to_cell(r, c_idx)}"

                if col["data_type"] == "text":
                    s_val = str(val) if val not in (None, "") else "—"
                    ws.write_string(r, c_idx, s_val, fmts["text"])
                    tracker.record(c_idx, s_val)
                elif col["data_type"] == "number":
                    c_fmt = dyn_cell_fmt[key]
                    if _is_valid_num(val):
                        fval = float(val)
                        ws.write_number(r, c_idx, fval, c_fmt)
                        tracker.record(c_idx, f"{fval:,.2f}", extra=len(col["unit"] or "") + 2)
                    else:
                        ws.write_blank(r, c_idx, None, c_fmt)
                elif col["data_type"] == "formula":
                    c_fmt = dyn_cell_fmt[key]
                    if key in fallback_f_keys or not col.get("formula_expr"):
                        # Dependency column was intentionally excluded -> write static cached value + note
                        if _is_valid_num(val):
                            ws.write_number(r, c_idx, float(val), c_fmt)
                            tracker.record(c_idx, f"{float(val):,.2f}", extra=len(col["unit"] or "") + 2)
                        else:
                            ws.write_blank(r, c_idx, None, c_fmt)
                        ws.write_comment(
                            r,
                            c_idx,
                            f"Вычисленное значение (исходная формула {col.get('formula_expr')}). "
                            "Зависимый столбец отключён при выборочной выгрузке.",
                        )
                    else:
                        excel_f = compile_to_excel_formula(col["formula_expr"], row_cell_map)
                        cached: float | str = float(val) if _is_valid_num(val) else ""
                        ws.write_formula(r, c_idx, excel_f, c_fmt, value=cached)
                        if _is_valid_num(val):
                            tracker.record(c_idx, f"{float(val):,.2f}", extra=len(col["unit"] or "") + 2)

            ws.write_string(r, after_start, var["source_url"] or "—", fmts["text"])
            ws.write_string(r, after_start + 1, var["notes"] or "—", fmts["text"])
            tracker.record(after_start, (var["source_url"] or "—")[:40])
            tracker.record(after_start + 1, (var["notes"] or "—")[:40])

        # Apply conflict-free Conditional Formatting + AutoFilter if rows exist
        if variants:
            first_r = header_row + 1
            last_r = header_row + len(variants)
            ws.autofilter(header_row, 0, last_r, after_start + len(sys_after) - 1)

            for col in exp_cols:
                if col["data_type"] not in ("number", "formula"):
                    continue
                c_idx = dyn_col_index[col["key"]]
                op = col["limit_op"] or "none"
                lmin = col["limit_min"]
                lmax = col["limit_max"]
                bounds = col.get("buffer_bounds") or {}
                has_margin = float(col.get("warn_margin_pct") or 0.0) > 0

                # Rule 1: Blank cells on constrained/scoring columns -> Yellow (stop_if_true=True)
                # Prevents Excel from treating blank cells as 0 in '<' comparisons!
                if op in ("<=", ">=", "between") or col.get("is_scoring"):
                    ws.conditional_format(
                        first_r,
                        c_idx,
                        last_r,
                        c_idx,
                        {
                            "type": "blanks",
                            "format": fmts["cf_yellow"],
                            "stop_if_true": True,
                        },
                    )

                # Rule 2: Red deal-breaker violation (stop_if_true=True)
                # Rule 3: Yellow buffer zone (stop_if_true=True)
                if op == "<=" and lmax is not None:
                    ws.conditional_format(
                        first_r,
                        c_idx,
                        last_r,
                        c_idx,
                        {
                            "type": "cell",
                            "criteria": ">",
                            "value": float(lmax),
                            "format": fmts["cf_red"],
                            "stop_if_true": True,
                        },
                    )
                    if has_margin and bounds.get("warn_low") is not None:
                        ws.conditional_format(
                            first_r,
                            c_idx,
                            last_r,
                            c_idx,
                            {
                                "type": "cell",
                                "criteria": "between",
                                "minimum": float(bounds["warn_low"]),
                                "maximum": float(lmax),
                                "format": fmts["cf_yellow"],
                                "stop_if_true": True,
                            },
                        )

                elif op == ">=" and lmin is not None:
                    ws.conditional_format(
                        first_r,
                        c_idx,
                        last_r,
                        c_idx,
                        {
                            "type": "cell",
                            "criteria": "<",
                            "value": float(lmin),
                            "format": fmts["cf_red"],
                            "stop_if_true": True,
                        },
                    )
                    if has_margin and bounds.get("warn_high") is not None:
                        ws.conditional_format(
                            first_r,
                            c_idx,
                            last_r,
                            c_idx,
                            {
                                "type": "cell",
                                "criteria": "between",
                                "minimum": float(lmin),
                                "maximum": float(bounds["warn_high"]),
                                "format": fmts["cf_yellow"],
                                "stop_if_true": True,
                            },
                        )

                elif op == "between" and lmin is not None and lmax is not None:
                    ws.conditional_format(
                        first_r,
                        c_idx,
                        last_r,
                        c_idx,
                        {
                            "type": "cell",
                            "criteria": "not between",
                            "minimum": float(lmin),
                            "maximum": float(lmax),
                            "format": fmts["cf_red"],
                            "stop_if_true": True,
                        },
                    )
                    if has_margin:
                        if bounds.get("warn_low_edge") is not None:
                            ws.conditional_format(
                                first_r,
                                c_idx,
                                last_r,
                                c_idx,
                                {
                                    "type": "cell",
                                    "criteria": "between",
                                    "minimum": float(lmin),
                                    "maximum": float(bounds["warn_low_edge"]),
                                    "format": fmts["cf_yellow"],
                                    "stop_if_true": True,
                                },
                            )
                        if bounds.get("warn_high_edge") is not None:
                            ws.conditional_format(
                                first_r,
                                c_idx,
                                last_r,
                                c_idx,
                                {
                                    "type": "cell",
                                    "criteria": "between",
                                    "minimum": float(bounds["warn_high_edge"]),
                                    "maximum": float(lmax),
                                    "format": fmts["cf_yellow"],
                                    "stop_if_true": True,
                                },
                            )

        tracker.apply(ws)


        return variant_cell_refs

    def _write_trade_study_sheet(
        self,
        wb: xlsxwriter.Workbook,
        sheet_name: str,
        analytics: dict[str, Any],
        passport_refs: dict[str, Any],
        variant_cell_refs: dict[tuple[int, str], str],
        fmts: dict[str, Any],
    ) -> dict[int, str]:
        ws = wb.add_worksheet(sheet_name)
        tracker = ColumnWidthTracker()
        ts = analytics["trade_study"]
        ranking = ts["ranking"]
        sc_cols = ts["scoring_columns"]

        ws.write_string(
            0, 0, f"МАТРИЦА РЕЛЕВАНТНОСТИ (TRADE STUDY) — {analytics['study']['title']}", fmts["title"]
        )

        if not ts["weights_valid"] and sc_cols:
            ws.write_string(
                1,
                0,
                f"Примечание: сумма весов критериев составляет {ts['raw_weight_sum']}% (!= 100%). В расчёте применена авто-нормализация весов.",
                fmts["status_warn"],
            )

        weight_row = 3
        header_row = 4
        first_data_row = 5

        base_headers = ["Место", "Вариант", "TRL", "Итоговый балл (0-100)"]
        for idx, h in enumerate(base_headers):
            ws.write_string(header_row, idx, h, fmts["th"])
            tracker.record(idx, h)

        ws.write_string(weight_row, 3, "Веса критериев (%):", fmts["th_sub"])

        raw_start_col = 4
        norm_start_col = raw_start_col + len(sc_cols)

        raw_fmts: dict[str, Any] = {}
        for i, sc in enumerate(sc_cols):
            r_col = raw_start_col + i
            n_col = norm_start_col + i
            dir_arrow = "↑" if sc["score_direction"] == "max" else "↓"
            u = sanitize_excel_unit(sc["unit"])
            r_title = f"{sc['label']} ({u}) {dir_arrow}" if u else f"{sc['label']} {dir_arrow}"
            n_title = f"Норм. [0..1]: {sc['label']}"

            ws.write_string(header_row, r_col, r_title, fmts["th"])
            ws.write_string(header_row, n_col, n_title, fmts["th"])
            tracker.record(r_col, r_title)
            tracker.record(n_col, n_title)

            ws.write_string(
                weight_row,
                r_col,
                "Больше-лучше" if sc["score_direction"] == "max" else "Меньше-лучше",
                fmts["th_sub"],
            )
            w_ref = passport_refs["weight_refs"].get(sc["key"])
            if w_ref:
                ws.write_formula(
                    weight_row, n_col, f"={w_ref}", fmts["pct_num"], value=float(sc["weight_pct"])
                )
            else:
                ws.write_number(weight_row, n_col, float(sc["weight_pct"]), fmts["pct_num"])

            vals = [item["values"].get(sc["key"]) for item in ranking]
            raw_fmts[sc["key"]] = self._make_col_format(
                fmts, build_unit_num_format(sc["unit"], vals)
            )

        ws.set_row(header_row, 28)
        trade_score_refs: dict[int, str] = {}

        if not ranking:
            ws.write_string(first_data_row, 0, "Нет кандидатов, прошедших жёсткие отсекатели.", fmts["text"])
            tracker.apply(ws)


            return trade_score_refs

        last_data_row = first_data_row + len(ranking) - 1
        score_col_letter = xl_col_to_name(3)
        score_range_abs = f"${score_col_letter}${first_data_row + 1}:${score_col_letter}${last_data_row + 1}"

        for idx, item in enumerate(ranking):
            r = first_data_row + idx
            vid = item["variant_id"]
            score_cell = xl_rowcol_to_cell(r, 3)
            trade_score_refs[vid] = f"'{sheet_name}'!{score_cell}"

            ws.write_formula(
                r,
                0,
                f"=RANK({score_cell},{score_range_abs})",
                fmts["int"],
                value=int(item["rank"]),
            )
            ws.write_string(r, 1, item["name"], fmts["text"])
            if _is_valid_num(item["trl"]):
                ws.write_number(r, 2, int(item["trl"]), fmts["int"])
            else:
                ws.write_blank(r, 2, None, fmts["int"])

            tracker.record(0, item["rank"])
            tracker.record(1, item["name"])
            tracker.record(2, "TRL 9")

            # Raw values (linked live to 2_База_вариантов where available) & Normalized Min-Max formulas
            for i, sc in enumerate(sc_cols):
                key = sc["key"]
                r_col = raw_start_col + i
                n_col = norm_start_col + i
                raw_val = item["values"].get(key)
                src_ref = variant_cell_refs.get((vid, key))
                c_fmt = raw_fmts[key]

                if src_ref:
                    cached_raw: float | str = float(raw_val) if _is_valid_num(raw_val) else ""
                    ws.write_formula(
                        r,
                        r_col,
                        f'=IF(ISBLANK({src_ref}),"",{src_ref})',
                        c_fmt,
                        value=cached_raw,
                    )
                else:
                    if _is_valid_num(raw_val):
                        ws.write_number(r, r_col, float(raw_val), c_fmt)
                    else:
                        ws.write_blank(r, r_col, None, c_fmt)

                if _is_valid_num(raw_val):
                    tracker.record(r_col, f"{float(raw_val):,.2f}", extra=len(sc["unit"] or "") + 2)

                raw_col_let = xl_col_to_name(r_col)
                raw_cell = xl_rowcol_to_cell(r, r_col)
                raw_rng = f"${raw_col_let}${first_data_row + 1}:${raw_col_let}${last_data_row + 1}"

                if sc["score_direction"] == "max":
                    norm_expr = f"({raw_cell}-MIN({raw_rng}))/(MAX({raw_rng})-MIN({raw_rng}))"
                else:
                    norm_expr = f"(MAX({raw_rng})-{raw_cell})/(MAX({raw_rng})-MIN({raw_rng}))"

                norm_formula = (
                    f"=IF(COUNT({raw_cell})=0,0,"
                    f"IF(MAX({raw_rng})=MIN({raw_rng}),1,IFERROR({norm_expr},0)))"
                )
                ws.write_formula(
                    r,
                    n_col,
                    norm_formula,
                    fmts["norm"],
                    value=float(item["norm_scores"].get(key, 0.0)),
                )

            if sc_cols:
                n_first_let = xl_col_to_name(norm_start_col)
                n_last_let = xl_col_to_name(norm_start_col + len(sc_cols) - 1)
                row_norm_rng = f"{n_first_let}{r + 1}:{n_last_let}{r + 1}"
                weights_rng_abs = (
                    f"${n_first_let}${weight_row + 1}:${n_last_let}${weight_row + 1}"
                )
                total_formula = (
                    f"=IFERROR(100*SUMPRODUCT({row_norm_rng},{weights_rng_abs})"
                    f"/SUM({weights_rng_abs}),0)"
                )
                ws.write_formula(
                    r,
                    3,
                    total_formula,
                    fmts["score"],
                    value=float(item["total_score"]),
                )
            else:
                ws.write_number(r, 3, 0.0, fmts["score"])
            tracker.record(3, f"{item['total_score']:.2f}")

        tracker.apply(ws)


        return trade_score_refs

    def _write_teo_and_risks_sheet(
        self,
        wb: xlsxwriter.Workbook,
        sheet_name: str,
        analytics: dict[str, Any],
        passport_refs: dict[str, Any],
        trade_score_refs: dict[int, str],
        fmts: dict[str, Any],
    ) -> None:
        ws = wb.add_worksheet(sheet_name)
        tracker = ColumnWidthTracker()
        teo = analytics["teo"]
        finalists = teo["finalists"]
        cur = teo["currency"]

        ws.write_string(
            0, 0, f"ТЕХНИКО-ЭКОНОМИЧЕСКОЕ ОБОСНОВАНИЕ (ТЭО) И РИСКИ — {analytics['study']['title']}", fmts["title"]
        )

        ws.write_string(2, 0, "Горизонт расчёта ТЭО N (лет)", fmts["label"])
        if passport_refs.get("horizon_ref"):
            ws.write_formula(
                2, 1, f"={passport_refs['horizon_ref']}", fmts["int"], value=int(teo["horizon_years"])
            )
        else:
            ws.write_number(2, 1, int(teo["horizon_years"]), fmts["int"])

        disc_pct = float(teo.get("discount_rate_pct", 12.0))
        ws.write_string(3, 0, "Ставка дисконтирования r (%)", fmts["label"])
        if passport_refs.get("discount_ref"):
            ws.write_formula(
                3, 1, f"={passport_refs['discount_ref']}", fmts["pct_num"], value=disc_pct
            )
        else:
            ws.write_number(3, 1, disc_pct, fmts["pct_num"])

        horizon_local_abs = "$B$3"
        rate_local_abs = "$B$4"
        ann_factor_val = float(teo.get("annuity_factor", float(teo["horizon_years"])))
        term_df_val = (1.0 + disc_pct / 100.0) ** (-int(teo["horizon_years"]))

        ws.write_string(4, 0, "Аннуитетный фактор дисконтирования A(r, N)", fmts["label"])
        ws.write_formula(
            4,
            1,
            f"=IF({rate_local_abs}<=0,{horizon_local_abs},(1-POWER(1+{rate_local_abs}/100,-{horizon_local_abs}))/({rate_local_abs}/100))",
            fmts["norm"],
            value=round(ann_factor_val, 6),
        )
        ws.write_string(5, 0, "Дисконт-фактор года N: (1+r)^(-N)", fmts["label"])
        ws.write_formula(
            5,
            1,
            f"=POWER(1+{rate_local_abs}/100,-{horizon_local_abs})",
            fmts["norm"],
            value=round(term_df_val, 6),
        )
        ann_abs = "$B$5"
        term_abs = "$B$6"

        tracker.record(0, "ОКР / NRE (разработка, портирование ПО, испытания, сертификация)")
        tracker.record(1, "100 000.00")

        r_head = 7
        ws.write_string(r_head, 0, f"Статья затрат / Показатель ({cur})", fmts["th"])

        if not finalists:
            ws.write_string(r_head + 1, 0, "Нет финалистов для расчёта ТЭО.", fmts["text"])
            next_section_row = r_head + 4
        else:
            for j, fin in enumerate(finalists):
                col_i = 1 + j
                h_text = f"#{fin['rank']} {fin['name']}"
                ws.write_string(r_head, col_i, h_text, fmts["th"])
                tracker.record(col_i, h_text)

            r_score = 8
            r_sec_capex = 9
            capex_rows = [
                (10, "Закупка оборудования / базовых лицензий", "capex_purchase"),
                (11, "Доставка, таможня и логистика", "capex_delivery"),
                (12, "ОКР / NRE (разработка, портирование ПО, испытания)", "capex_nre"),
                (13, "Интеграция, монтаж и пусконаладка", "capex_integration"),
                (14, "Обучение персонала", "capex_training"),
            ]
            r_capex_total = 15
            r_sec_opex = 16
            opex_rows = [
                (17, "Сервисное обслуживание и ремонт", "opex_maintenance"),
                (18, "Расходные материалы и ЗИП", "opex_consumables"),
                (19, "Подписки / продление ПО", "opex_licenses"),
                (20, "Энергозатраты", "opex_energy"),
            ]
            r_opex_total = 21
            r_sec_inputs = 22
            r_benefit = 23
            r_salvage = 24
            r_pos = 25

            r_sec_lcc = 26
            r_tco = 27
            r_pv_tco = 28
            r_eac = 29
            r_cost_per_score = 30
            r_pareto = 31

            r_sec_dcf = 32
            r_net = 33
            r_pv_in = 34
            r_npv = 35
            r_rnpv = 36
            r_irr = 37
            r_pi = 38
            r_pp = 39
            r_dpp = 40
            r_roi = 41

            r_sec_cf = 42
            cf_horizon = min(int(teo["horizon_years"]), 30)
            r_cf_start = 43

            ws.write_string(r_score, 0, "Рейтинговый балл Trade Study (0-100)", fmts["label"])
            ws.write_string(r_sec_capex, 0, "1. Единовременные капитальные и R&D-затраты (CAPEX + NRE)", fmts["section"])
            for rr, lbl, _ in capex_rows:
                ws.write_string(rr, 0, lbl, fmts["text"])
            ws.write_string(r_capex_total, 0, "Итого CAPEX (включая NRE)", fmts["label"])

            ws.write_string(r_sec_opex, 0, "2. Операционные затраты в год (OPEX / год)", fmts["section"])
            for rr, lbl, _ in opex_rows:
                ws.write_string(rr, 0, lbl, fmts["text"])
            ws.write_string(r_opex_total, 0, "Итого OPEX в год", fmts["label"])

            ws.write_string(r_sec_inputs, 0, "3. Эффект, завершение ЖЦ и вероятность успеха R&D", fmts["section"])
            ws.write_string(r_benefit, 0, "Ожидаемый валовой годовой эффект", fmts["text"])
            ws.write_string(r_salvage, 0, "Остаточная стоимость (или '-' утилизация) в конце года N", fmts["text"])
            ws.write_string(r_pos, 0, "Вероятность технического успеха R&D (PoS, %)", fmts["text"])

            ws.write_string(r_sec_lcc, 0, "4. Затраты ЖЦ (LCC) и синтез 'Стоимость - Эффективность' (INCOSE)", fmts["section"])
            ws.write_string(r_tco, 0, "TCO номинальный за N лет (CAPEX + N*OPEX - Остаточная)", fmts["label"])
            ws.write_string(r_pv_tco, 0, "Дисконтированный TCO (PV LCC при ставке r%)", fmts["label"])
            ws.write_string(r_eac, 0, "Эквивалентные годовые затраты владения (EAC)", fmts["label"])
            ws.write_string(r_cost_per_score, 0, "Цена 1 балла тех. качества (PV TCO / Балл)", fmts["label"])
            ws.write_string(r_pareto, 0, "Статус Cost-Effectiveness (граница Парето)", fmts["label"])

            ws.write_string(r_sec_dcf, 0, "5. Инвестиционная эффективность и окупаемость (DCF)", fmts["section"])
            ws.write_string(r_net, 0, "Чистый годовой поток (E_net = Эффект - OPEX)", fmts["label"])
            ws.write_string(r_pv_in, 0, "Дисконтированный приток выгод (PV_in)", fmts["label"])
            ws.write_string(r_npv, 0, "NPV (Чистая приведённая стоимость)", fmts["label"])
            ws.write_string(r_rnpv, 0, "rNPV (Риск-скорректированный NPV с учётом PoS%)", fmts["label"])
            ws.write_string(r_irr, 0, "IRR (Внутренняя норма доходности, %)", fmts["label"])
            ws.write_string(r_pi, 0, "PI (Индекс рентабельности инвестиций = PV_in / CAPEX)", fmts["label"])
            ws.write_string(r_pp, 0, "Простой срок окупаемости (PP, лет)", fmts["label"])
            ws.write_string(r_dpp, 0, "Дисконтированный срок окупаемости (DPP, лет)", fmts["label"])
            ws.write_string(r_roi, 0, "ROI номинальный за N лет (%)", fmts["label"])

            ws.write_string(r_sec_cf, 0, f"6. Потоки денежных средств по годам (t = 0..{cf_horizon} для IRR)", fmts["section"])
            for t_yr in range(cf_horizon + 1):
                lbl_cf = "Год 0 (Стартовый CAPEX + NRE)" if t_yr == 0 else f"Год {t_yr}"
                ws.write_string(r_cf_start + t_yr, 0, lbl_cf, fmts["text"])

            section_rows = (r_sec_capex, r_sec_opex, r_sec_inputs, r_sec_lcc, r_sec_dcf, r_sec_cf)

            for j, fin in enumerate(finalists):
                c = 1 + j
                c_let = xl_col_to_name(c)
                for sr in section_rows:
                    ws.write_blank(sr, c, None, fmts["section"])

                ts_ref = trade_score_refs.get(fin["variant_id"])
                if ts_ref:
                    ws.write_formula(
                        r_score, c, f"={ts_ref}", fmts["score"], value=float(fin["total_score"])
                    )
                else:
                    ws.write_number(r_score, c, float(fin["total_score"]), fmts["score"])

                for rr, _, fld in capex_rows:
                    ws.write_number(rr, c, float(fin[fld]), fmts["money"])
                ws.write_formula(
                    r_capex_total,
                    c,
                    f"=SUM({c_let}{capex_rows[0][0] + 1}:{c_let}{capex_rows[-1][0] + 1})",
                    fmts["money_bold"],
                    value=float(fin["capex_total"]),
                )

                for rr, _, fld in opex_rows:
                    ws.write_number(rr, c, float(fin[fld]), fmts["money"])
                ws.write_formula(
                    r_opex_total,
                    c,
                    f"=SUM({c_let}{opex_rows[0][0] + 1}:{c_let}{opex_rows[-1][0] + 1})",
                    fmts["money_bold"],
                    value=float(fin["opex_yearly"]),
                )

                ws.write_number(r_benefit, c, float(fin["annual_benefit"]), fmts["money"])
                ws.write_number(r_salvage, c, float(fin["salvage_value"]), fmts["money"])
                ws.write_number(r_pos, c, float(fin["pos_pct"]), fmts["pct_num"])

                score_cell = f"{c_let}{r_score + 1}"
                capex_cell = f"{c_let}{r_capex_total + 1}"
                opex_cell = f"{c_let}{r_opex_total + 1}"
                ben_cell = f"{c_let}{r_benefit + 1}"
                salv_cell = f"{c_let}{r_salvage + 1}"
                pos_cell = f"{c_let}{r_pos + 1}"
                pv_tco_cell = f"{c_let}{r_pv_tco + 1}"
                net_cell = f"{c_let}{r_net + 1}"
                pv_in_cell = f"{c_let}{r_pv_in + 1}"
                npv_cell = f"{c_let}{r_npv + 1}"

                # Section 4: LCC & Cost-Effectiveness
                ws.write_formula(
                    r_tco,
                    c,
                    f"={capex_cell}+{horizon_local_abs}*{opex_cell}-{salv_cell}",
                    fmts["money_bold"],
                    value=float(fin["tco"]),
                )
                ws.write_formula(
                    r_pv_tco,
                    c,
                    f"={capex_cell}+{ann_abs}*{opex_cell}-{term_abs}*{salv_cell}",
                    fmts["money_kpi"],
                    value=float(fin["pv_tco"]),
                )
                ws.write_formula(
                    r_eac,
                    c,
                    f'=IFERROR({pv_tco_cell}/{ann_abs},"")',
                    fmts["money_bold"],
                    value=float(fin["eac"]),
                )
                cps_cached: float | str = (
                    float(fin["cost_per_score"]) if fin["cost_per_score"] is not None else "—"
                )
                ws.write_formula(
                    r_cost_per_score,
                    c,
                    f'=IF({score_cell}<=0,"—",IFERROR({pv_tco_cell}/{score_cell},"—"))',
                    fmts["money_kpi"],
                    value=cps_cached,
                )
                ws.write_string(
                    r_pareto,
                    c,
                    fin["pareto_label"],
                    fmts["status_ok"] if fin["is_pareto_optimal"] else fmts["status_warn"],
                )

                # Section 5: DCF Investment KPIs
                ws.write_formula(
                    r_net,
                    c,
                    f"={ben_cell}-{opex_cell}",
                    fmts["money_bold"],
                    value=float(fin["net_annual_effect"]),
                )
                ws.write_formula(
                    r_pv_in,
                    c,
                    f"={ann_abs}*{net_cell}+{term_abs}*{salv_cell}",
                    fmts["money_bold"],
                    value=float(fin["pv_inflows"]),
                )
                ws.write_formula(
                    r_npv,
                    c,
                    f"=-{capex_cell}+{pv_in_cell}",
                    fmts["money_kpi"],
                    value=float(fin["npv"]),
                )
                ws.write_formula(
                    r_rnpv,
                    c,
                    f"=-{capex_cell}+IF({pv_in_cell}>0,({pos_cell}/100)*{pv_in_cell},{pv_in_cell})",
                    fmts["money_kpi"],
                    value=float(fin["rnpv"]),
                )

                # Section 6: Cash Flow rows for live IRR
                for t_yr in range(cf_horizon + 1):
                    rr_cf = r_cf_start + t_yr
                    if t_yr == 0:
                        ws.write_formula(
                            rr_cf, c, f"=-{capex_cell}", fmts["money"], value=-float(fin["capex_total"])
                        )
                    elif t_yr < cf_horizon:
                        ws.write_formula(
                            rr_cf, c, f"={net_cell}", fmts["money"], value=float(fin["net_annual_effect"])
                        )
                    else:
                        ws.write_formula(
                            rr_cf,
                            c,
                            f"={net_cell}+{salv_cell}",
                            fmts["money"],
                            value=float(fin["net_annual_effect"] + fin["salvage_value"]),
                        )

                cf_rng = f"{c_let}{r_cf_start + 1}:{c_let}{r_cf_start + cf_horizon + 1}"
                irr_cached: float | str = (
                    float(fin["irr_pct"]) if fin["irr_pct"] is not None else "—"
                )
                ws.write_formula(
                    r_irr,
                    c,
                    f'=IFERROR(IRR({cf_rng})*100,"—")',
                    fmts["pct_bold"],
                    value=irr_cached,
                )

                pi_cached: float | str = float(fin["pi"]) if fin["pi"] is not None else "—"
                ws.write_formula(
                    r_pi,
                    c,
                    f'=IF({capex_cell}<=0,"—",IFERROR({pv_in_cell}/{capex_cell},"—"))',
                    fmts["ratio_bold"],
                    value=pi_cached,
                )

                pp_cached: float | str = (
                    float(fin["payback_years"])
                    if fin["payback_years"] is not None
                    else "Не окупается"
                )
                ws.write_formula(
                    r_pp,
                    c,
                    f'=IF({net_cell}<=0,"Не окупается",IFERROR({capex_cell}/{net_cell},"Не окупается"))',
                    fmts["years_bold"],
                    value=pp_cached,
                )

                dpp_cached: float | str = (
                    float(fin["dpp_years"]) if fin["dpp_years"] is not None else fin["dpp_display"]
                )
                ws.write_formula(
                    r_dpp,
                    c,
                    f'=IF({npv_cell}<0,"Не окуп.",IF({net_cell}<=0,"Не окуп.",IF({rate_local_abs}<=0,IFERROR({capex_cell}/{net_cell},"Не окуп."),IFERROR(-LN(1-({capex_cell}*({rate_local_abs}/100))/{net_cell})/LN(1+{rate_local_abs}/100),{horizon_local_abs}))))',
                    fmts["years_bold"],
                    value=dpp_cached,
                )

                roi_cached: float | str = (
                    float(fin["roi_pct"]) if fin["roi_pct"] is not None else "—"
                )
                ws.write_formula(
                    r_roi,
                    c,
                    f'=IF({capex_cell}<=0,"—",IFERROR((({net_cell}*{horizon_local_abs}+{salv_cell}-{capex_cell})/{capex_cell})*100,"—"))',
                    fmts["pct_bold"],
                    value=roi_cached,
                )
                tracker.record(c, f"{fin['pv_tco']:,.2f} {cur}")

            next_section_row = r_cf_start + cf_horizon + 3

        # Risk Matrix section
        ws.write_string(next_section_row, 0, "Матрица технических и проектных рисков", fmts["title"])
        rk_head = next_section_row + 1
        rk_headers = [
            "Вариант",
            "Описание риска",
            "Вероятность P (1-5)",
            "Влияние I (1-5)",
            "Индекс риска (P*I)",
            "Мера митигации",
        ]
        for ci, h in enumerate(rk_headers):
            ws.write_string(rk_head, ci, h, fmts["th"])
            tracker.record(ci, h)

        risks = analytics["risks"]
        if not risks:
            ws.write_string(rk_head + 1, 0, "Риски не зарегистрированы.", fmts["text"])
        else:
            for idx, rk in enumerate(risks):
                rr = rk_head + 1 + idx
                ws.write_string(rr, 0, rk["variant_name"], fmts["text"])
                ws.write_string(rr, 1, rk["description"], fmts["text"])
                ws.write_number(rr, 2, int(rk["probability"]), fmts["int"])
                ws.write_number(rr, 3, int(rk["impact"]), fmts["int"])
                p_cell = xl_rowcol_to_cell(rr, 2)
                i_cell = xl_rowcol_to_cell(rr, 3)
                ws.write_formula(
                    rr, 4, f"={p_cell}*{i_cell}", fmts["int"], value=int(rk["risk_index"])
                )
                ws.write_string(rr, 5, rk["mitigation"] or "—", fmts["text"])

                tracker.record(0, rk["variant_name"])
                tracker.record(1, rk["description"][:42])
                tracker.record(5, (rk["mitigation"] or "—")[:42])

            first_rk = rk_head + 1
            last_rk = rk_head + len(risks)
            ws.conditional_format(
                first_rk,
                4,
                last_rk,
                4,
                {
                    "type": "cell",
                    "criteria": ">=",
                    "value": 15,
                    "format": fmts["cf_red"],
                    "stop_if_true": True,
                },
            )
            ws.conditional_format(
                first_rk,
                4,
                last_rk,
                4,
                {
                    "type": "cell",
                    "criteria": "between",
                    "minimum": 7,
                    "maximum": 14,
                    "format": fmts["cf_yellow"],
                    "stop_if_true": True,
                },
            )
            ws.conditional_format(
                first_rk,
                4,
                last_rk,
                4,
                {
                    "type": "cell",
                    "criteria": "<=",
                    "value": 6,
                    "format": fmts["cf_green"],
                    "stop_if_true": True,
                },
            )

        tracker.apply(ws)



    def _write_rejected_sheet(
        self,
        wb: xlsxwriter.Workbook,
        sheet_name: str,
        analytics: dict[str, Any],
        exp_cols: list[dict[str, Any]],
        fmts: dict[str, Any],
    ) -> None:
        ws = wb.add_worksheet(sheet_name)
        tracker = ColumnWidthTracker()
        rejected = analytics["rejected_variants"]

        ws.write_string(
            0,
            0,
            f"ОТСЕЯННЫЕ ВАРИАНТЫ (ЖУРНАЛ ТРАССИРУЕМОСТИ DEAL-BREAKERS) — {analytics['study']['title']}",
            fmts["title"],
        )

        hr = 2
        fixed_h = ["№", "Вариант", "Производитель", "TRL", "Причины отсева"]
        for i, h in enumerate(fixed_h):
            ws.write_string(hr, i, h, fmts["th"])
            tracker.record(i, h)

        col_fmts_norm: dict[str, Any] = {}
        col_fmts_bad: dict[str, Any] = {}
        for j, col in enumerate(exp_cols):
            ci = len(fixed_h) + j
            u = sanitize_excel_unit(col["unit"])
            ht = f"{col['label']} ({u})" if u else col["label"]
            ws.write_string(hr, ci, ht, fmts["th"])
            tracker.record(ci, ht)
            if col["data_type"] in ("number", "formula"):
                n_fmt = build_unit_num_format(
                    col["unit"], [v["values"].get(col["key"]) for v in rejected]
                )
                col_fmts_norm[col["key"]] = self._make_col_format(fmts, n_fmt)
                col_fmts_bad[col["key"]] = self._make_col_format(fmts, n_fmt, violation=True)

        if not rejected:
            ws.write_string(hr + 1, 0, "Отсеянных вариантов нет.", fmts["text"])
            tracker.apply(ws)


            return

        for idx, var in enumerate(rejected):
            r = hr + 1 + idx
            ws.write_number(r, 0, idx + 1, fmts["int"])
            ws.write_string(r, 1, var["name"], fmts["text"])
            ws.write_string(r, 2, var["vendor"] or "—", fmts["text"])
            if _is_valid_num(var["trl"]):
                ws.write_number(r, 3, int(var["trl"]), fmts["int"])
            else:
                ws.write_blank(r, 3, None, fmts["int"])
            ws.write_string(r, 4, var["rejection_summary"] or "—", fmts["status_bad"])

            tracker.record(1, var["name"])
            tracker.record(2, var["vendor"] or "—")
            tracker.record(4, (var["rejection_summary"] or "—")[:42])

            for j, col in enumerate(exp_cols):
                ci = len(fixed_h) + j
                key = col["key"]
                val = var["values"].get(key)
                is_bad = var["cell_status"].get(key) == "violation"

                if col["data_type"] == "text":
                    s_val = str(val) if val not in (None, "") else "—"
                    ws.write_string(r, ci, s_val, fmts["status_bad"] if is_bad else fmts["text"])
                    tracker.record(ci, s_val)
                else:
                    c_fmt = col_fmts_bad[key] if is_bad else col_fmts_norm[key]
                    if _is_valid_num(val):
                        fval = float(val)
                        ws.write_number(r, ci, fval, c_fmt)
                        tracker.record(ci, f"{fval:,.2f}", extra=len(col["unit"] or "") + 2)
                    else:
                        ws.write_blank(r, ci, None, c_fmt)

        tracker.apply(ws)

    def _write_gost_passport_sheet(
        self,
        wb: xlsxwriter.Workbook,
        sheet_name: str,
        analytics: dict[str, Any],
        fmts: dict[str, Any],
    ) -> dict[str, Any]:
        ws = wb.add_worksheet(sheet_name)
        tracker = ColumnWidthTracker()
        st = analytics["study"]

        funding_map = {
            "sgd_1pct": "Отчисления недропользователей 1% СГД (КБК 401103)",
            "own": "Собственные средства предприятия",
            "science_fund": "Грант коммерциализации РННТД (АО «Фонд науки»)",
            "samruk": "Инновационная программа (АО «ФНБ «Самрук-Казына»)",
        }

        ws.write_string(0, 0, f"ТИТУЛЬНЫЙ ЛИСТ И ПАСПОРТ НИОКР (ГОСТ 7.32-2017 / ГОСТ 15.101): {st['title']}", fmts["title"])

        meta_rows = [
            ("Наименование темы НИОКР", st["title"], "str", ""),
            ("Организация-исполнитель / заказчик (РК)", st.get("org_name") or "—", "str", ""),
            ("Шифр темы / номер ТЗ", st.get("topic_code") or "—", "str", ""),
            ("Индекс УДК / МРНТИ", st.get("udk_code") or "—", "str", ""),
            ("Гриф УТВЕРЖДАЮ", st.get("approver_info") or "—", "str", ""),
            ("Руководитель / Исполнитель", st["author"] or "—", "str", ""),
            ("Источник финансирования НИОКР", funding_map.get(st.get("funding_source") or "own", "Собственные средства"), "str", ""),
            ("Цель работы и обязательные требования ТЗ", st["goal"] or "—", "str", ""),
            ("Базовая валюта расчётов РК", st["currency"], "str", ""),
            ("Расчётный курс ₸ за 1 $ (USD/KZT)", float(st.get("exchange_rate_kzt", 500.0)), "dec2", "fx_ref"),
            ("Горизонт расчёта N (лет)", int(st["horizon_years"]), "int", "horizon_ref"),
            ("Норматив дисконтирования E_н / r (%)", float(st.get("discount_rate_pct", 16.0)), "pct", "discount_ref"),
            ("Ставка КПН РК (%)", float(st.get("cit_rate_pct", 20.0)), "pct", "cit_ref"),
            ("Ставка НДС РК (%)", float(st.get("vat_rate_pct", 16.0)), "pct", "vat_ref"),
            ("Входной НДС принимается в зачёт (1=Да, 0=Нет)", 1 if st.get("vat_recoverable", True) else 0, "int", "vat_rec_ref"),
            ("Налоговый стимул НИОКР по НК РК (1=Да, 0=Нет)", 1 if st.get("niokr_tax_incentive", True) else 0, "int", "shield_ref"),
            ("Базовый образец сравнения (ГОСТ 2.116-84)", analytics["trade_study"]["baseline"]["name"], "str", ""),
        ]

        refs: dict[str, Any] = {"weight_refs": {}}
        for offset, (k_label, val, kind, ref_key) in enumerate(meta_rows):
            r = 2 + offset
            ws.write_string(r, 0, k_label, fmts["label"])
            tracker.record(0, k_label)
            if kind == "int":
                ws.write_number(r, 1, int(val), fmts["int"])
            elif kind == "pct":
                ws.write_number(r, 1, float(val), fmts["pct_num"])
            elif kind == "dec2":
                ws.write_number(r, 1, float(val), fmts["dec2"])
            else:
                ws.write_string(r, 1, str(val), fmts["text"])
            if ref_key:
                refs[ref_key] = f"'{sheet_name}'!{xl_rowcol_to_cell(r, 1, row_abs=True, col_abs=True)}"
            tracker.record(1, val)

        start_r = 2 + len(meta_rows) + 2
        ws.write_string(start_r - 1, 0, "Показатели качества ТЗ, ограничительные условия и коэффициенты весомости", fmts["title"])
        headers = [
            "Код (key)",
            "Показатель качества",
            "Тип",
            "Ед. изм.",
            "Формула",
            "Норма по ТЗ",
            "Допуск %",
            "В КУ ГОСТ",
            "Направление",
            "Вес m_i (%)",
        ]
        for c_idx, h in enumerate(headers):
            ws.write_string(start_r, c_idx, h, fmts["th"])
            tracker.record(c_idx, h)

        cols = analytics["columns"]
        for idx, col in enumerate(cols):
            r = start_r + 1 + idx
            op = col["limit_op"] or "none"
            if op == "<=" and col["limit_max"] is not None:
                lim_text = f"<= {col['limit_max']}"
            elif op == ">=" and col["limit_min"] is not None:
                lim_text = f">= {col['limit_min']}"
            elif op == "between" and col["limit_min"] is not None and col["limit_max"] is not None:
                lim_text = f"[{col['limit_min']}; {col['limit_max']}]"
            else:
                lim_text = "нет"

            is_sc = bool(col["is_scoring"] and col["data_type"] in ("number", "formula"))
            dir_text = ("Больше — лучше" if col["score_direction"] == "max" else "Меньше — лучше") if is_sc else "—"
            w_val = float(col["weight_pct"] or 0.0) if is_sc else 0.0

            ws.write_string(r, 0, col["key"], fmts["text"])
            ws.write_string(r, 1, col["label"], fmts["text"])
            ws.write_string(r, 2, col["data_type"], fmts["text_center"])
            ws.write_string(r, 3, col["unit"] or "—", fmts["text_center"])
            ws.write_string(r, 4, col["formula_expr"] or "—", fmts["text"])
            ws.write_string(r, 5, lim_text, fmts["text_center"])
            ws.write_number(r, 6, float(col["warn_margin_pct"] or 0.0), fmts["pct_num"])
            ws.write_string(r, 7, "Да" if is_sc else "Нет", fmts["text_center"])
            ws.write_string(r, 8, dir_text, fmts["text_center"])
            ws.write_number(r, 9, w_val, fmts["pct_num"])

            if is_sc:
                refs["weight_refs"][col["key"]] = (
                    f"'{sheet_name}'!{xl_rowcol_to_cell(r, 9, row_abs=True, col_abs=True)}"
                )
            tracker.record(1, col["label"])

        if cols:
            sum_r = start_r + 1 + len(cols)
            first_w = xl_rowcol_to_cell(start_r + 1, 9)
            last_w = xl_rowcol_to_cell(sum_r - 1, 9)
            ws.write_string(sum_r, 8, "Сумма весов:", fmts["label"])
            ws.write_formula(
                sum_r,
                9,
                f"=SUM({first_w}:{last_w})",
                fmts["pct_bold"],
                value=float(analytics["summary"]["raw_weight_sum"]),
            )

        tracker.apply(ws)
        return refs

    def _write_gost_qualimetry_sheet(
        self,
        wb: xlsxwriter.Workbook,
        sheet_name: str,
        analytics: dict[str, Any],
        passport_refs: dict[str, Any],
        variant_cell_refs: dict[tuple[int, str], str],
        fmts: dict[str, Any],
    ) -> dict[int, str]:
        ws = wb.add_worksheet(sheet_name)
        tracker = ColumnWidthTracker()
        ts = analytics["trade_study"]
        ranking = ts["ranking"]
        sc_cols = ts["scoring_columns"]
        base_info = ts["baseline"]

        ws.write_string(
            0,
            0,
            f"КАРТА ТЕХНИЧЕСКОГО УРОВНЯ И КАЧЕСТВА ПРОДУКЦИИ (ГОСТ 2.116-84) — {analytics['study']['title']}",
            fmts["title"],
        )
        ws.write_string(1, 0, f"Базовый образец (эталон): {base_info['name']}", fmts["label"])

        base_row = 3
        weight_row = 4
        header_row = 5
        first_data_row = 6

        base_headers = ["Место", "Наименование образца", "УГТ", "Тех. уровень К_ту", "Заключение ГОСТ 2.116"]
        for idx, h in enumerate(base_headers):
            ws.write_string(header_row, idx, h, fmts["th"])
            tracker.record(idx, h)

        ws.write_string(base_row, 3, "Эталон P_баз:", fmts["th_sub"])
        ws.write_string(weight_row, 3, "Вес m_i (%):", fmts["th_sub"])

        raw_start_col = 5
        q_start_col = raw_start_col + len(sc_cols)

        raw_fmts: dict[str, Any] = {}
        for i, sc in enumerate(sc_cols):
            r_col = raw_start_col + i
            q_col = q_start_col + i
            arrow = "↑" if sc["score_direction"] == "max" else "↓"
            u = sanitize_excel_unit(sc["unit"])
            r_title = f"{sc['label']} ({u}) {arrow}" if u else f"{sc['label']} {arrow}"
            q_title = f"q_i: {sc['label']}"

            ws.write_string(header_row, r_col, r_title, fmts["th"])
            ws.write_string(header_row, q_col, q_title, fmts["th"])
            tracker.record(r_col, r_title)
            tracker.record(q_col, q_title)

            vals = [item["values"].get(sc["key"]) for item in ranking]
            c_fmt = self._make_col_format(fmts, build_unit_num_format(sc["unit"], vals))
            raw_fmts[sc["key"]] = c_fmt

            b_val = sc.get("baseline_val")
            base_var_id = base_info.get("variant_id")
            b_src_ref = variant_cell_refs.get((base_var_id, sc["key"])) if base_var_id else None
            if b_src_ref and _is_valid_num(b_val):
                ws.write_formula(base_row, r_col, f"={b_src_ref}", c_fmt, value=float(b_val))
            elif _is_valid_num(b_val):
                ws.write_number(base_row, r_col, float(b_val), c_fmt)
            else:
                ws.write_blank(base_row, r_col, None, c_fmt)

            ws.write_string(
                weight_row,
                r_col,
                "Больше-лучше" if sc["score_direction"] == "max" else "Меньше-лучше",
                fmts["th_sub"],
            )
            w_ref = passport_refs["weight_refs"].get(sc["key"])
            if w_ref:
                ws.write_formula(weight_row, q_col, f"={w_ref}", fmts["pct_num"], value=float(sc["weight_pct"]))
            else:
                ws.write_number(weight_row, q_col, float(sc["weight_pct"]), fmts["pct_num"])

        ktu_refs: dict[int, str] = {}
        if not ranking:
            ws.write_string(first_data_row, 0, "Нет допущенных вариантов.", fmts["text"])
            tracker.apply(ws)
            return ktu_refs

        last_data_row = first_data_row + len(ranking) - 1
        ktu_let = xl_col_to_name(3)
        ktu_rng_abs = f"${ktu_let}${first_data_row + 1}:${ktu_let}${last_data_row + 1}"

        for idx, item in enumerate(ranking):
            r = first_data_row + idx
            vid = item["variant_id"]
            ktu_cell = xl_rowcol_to_cell(r, 3)
            ktu_refs[vid] = f"'{sheet_name}'!{ktu_cell}"

            ws.write_formula(r, 0, f"=RANK({ktu_cell},{ktu_rng_abs})", fmts["int"], value=int(item["rank"]))
            disp_name = f"{item['name']} [Эталон]" if item.get("is_baseline") else item["name"]
            ws.write_string(r, 1, disp_name, fmts["text"])
            if _is_valid_num(item["trl"]):
                ws.write_number(r, 2, int(item["trl"]), fmts["int"])
            else:
                ws.write_blank(r, 2, None, fmts["int"])

            tracker.record(1, disp_name)

            for i, sc in enumerate(sc_cols):
                key = sc["key"]
                r_col = raw_start_col + i
                q_col = q_start_col + i
                raw_val = item["values"].get(key)
                src_ref = variant_cell_refs.get((vid, key))
                c_fmt = raw_fmts[key]

                if src_ref:
                    cached_raw: float | str = float(raw_val) if _is_valid_num(raw_val) else ""
                    ws.write_formula(r, r_col, f'=IF(ISBLANK({src_ref}),"",{src_ref})', c_fmt, value=cached_raw)
                else:
                    if _is_valid_num(raw_val):
                        ws.write_number(r, r_col, float(raw_val), c_fmt)
                    else:
                        ws.write_blank(r, r_col, None, c_fmt)

                raw_cell = xl_rowcol_to_cell(r, r_col)
                base_cell_abs = xl_rowcol_to_cell(base_row, r_col, row_abs=True, col_abs=True)
                if sc["score_direction"] == "max":
                    q_expr = f"{raw_cell}/{base_cell_abs}"
                else:
                    q_expr = f"{base_cell_abs}/{raw_cell}"

                q_formula = f"=IF(COUNT({raw_cell})=0,0,IF({raw_cell}={base_cell_abs},1,IFERROR({q_expr},0)))"
                ws.write_formula(
                    r,
                    q_col,
                    q_formula,
                    fmts["norm"],
                    value=float(item["norm_scores"].get(key, 0.0)),
                )

            if sc_cols:
                q_first_let = xl_col_to_name(q_start_col)
                q_last_let = xl_col_to_name(q_start_col + len(sc_cols) - 1)
                row_q_rng = f"{q_first_let}{r + 1}:{q_last_let}{r + 1}"
                weights_rng_abs = f"${q_first_let}${weight_row + 1}:${q_last_let}${weight_row + 1}"
                ktu_formula = f"=IFERROR(SUMPRODUCT({row_q_rng},{weights_rng_abs})/SUM({weights_rng_abs}),0)"
                ws.write_formula(r, 3, ktu_formula, fmts["ratio_bold"], value=float(item["k_tu"]))
            else:
                ws.write_number(r, 3, 0.0, fmts["ratio_bold"])

            ws.write_formula(
                r,
                4,
                f'=IF({ktu_cell}>1.02,"Превосходит базовый уровень",IF({ktu_cell}>=0.98,"Соответствует базовому уровню","Уступает базовому образцу"))',
                fmts["status_ok"] if item["k_tu"] >= 0.98 else fmts["status_warn"],
                value=item["gost_verdict"],
            )
            tracker.record(4, "Превосходит базовый уровень")

        tracker.apply(ws)
        return ktu_refs

    def _write_gost_kz_teo_sheet(
        self,
        wb: xlsxwriter.Workbook,
        sheet_name: str,
        analytics: dict[str, Any],
        passport_refs: dict[str, Any],
        ktu_refs: dict[int, str],
        fmts: dict[str, Any],
    ) -> None:
        ws = wb.add_worksheet(sheet_name)
        tracker = ColumnWidthTracker()
        teo = analytics["teo"]
        finalists = teo["finalists"]
        cur = teo["currency"]

        ws.write_string(
            0,
            0,
            f"СМЕТА НИОКР И ТЕХНИКО-ЭКОНОМИЧЕСКОЕ ОБОСНОВАНИЕ (ГОСТ / НК РК) — {analytics['study']['title']}",
            fmts["title"],
        )

        # Control parameters block linked live to 1_Паспорт_НИОКР
        ws.write_string(2, 0, "Горизонт расчёта N (лет)", fmts["label"])
        ws.write_formula(2, 1, f"={passport_refs['horizon_ref']}", fmts["int"], value=int(teo["horizon_years"]))
        ws.write_string(3, 0, "Норматив дисконтирования E_н / r (%)", fmts["label"])
        ws.write_formula(3, 1, f"={passport_refs['discount_ref']}", fmts["pct_num"], value=float(teo["discount_rate_pct"]))
        ws.write_string(4, 0, "Ставка КПН РК (%)", fmts["label"])
        ws.write_formula(4, 1, f"={passport_refs['cit_ref']}", fmts["pct_num"], value=float(teo["cit_rate_pct"]))
        ws.write_string(5, 0, "Ставка НДС РК (%)", fmts["label"])
        ws.write_formula(5, 1, f"={passport_refs['vat_ref']}", fmts["pct_num"], value=float(teo["vat_rate_pct"]))
        ws.write_string(6, 0, "НДС в зачёт (1=Да, 0=Нет)", fmts["label"])
        ws.write_formula(6, 1, f"={passport_refs['vat_rec_ref']}", fmts["int"], value=1 if teo["vat_recoverable"] else 0)
        ws.write_string(7, 0, "Льгота НИОКР НК РК (1=Да, 0=Нет)", fmts["label"])
        ws.write_formula(7, 1, f"={passport_refs['shield_ref']}", fmts["int"], value=1 if teo["niokr_tax_incentive"] else 0)

        ann_val = float(teo["annuity_factor"])
        term_val = (1.0 + float(teo["discount_rate_pct"]) / 100.0) ** (-int(teo["horizon_years"]))
        ws.write_string(8, 0, "Аннуитетный фактор A(r, N)", fmts["label"])
        ws.write_formula(8, 1, "=IF($B$4<=0,$B$3,(1-POWER(1+$B$4/100,-$B$3))/($B$4/100))", fmts["norm"], value=round(ann_val, 6))
        ws.write_string(9, 0, "Дисконт-фактор года N: (1+r)^(-N)", fmts["label"])
        ws.write_formula(9, 1, "=POWER(1+$B$4/100,-$B$3)", fmts["norm"], value=round(term_val, 6))
        ws.write_string(10, 0, "Курс тенге за 1 доллар США (₸/$)", fmts["label"])
        ws.write_formula(10, 1, f"={passport_refs['fx_ref']}", fmts["dec2"], value=float(teo.get("exchange_rate_kzt", 500.0)))

        n_abs = "$B$3"
        r_abs = "$B$4"
        cit_abs = "$B$5"
        vat_abs = "$B$6"
        vat_rec_abs = "$B$7"
        shield_abs = "$B$8"
        ann_abs = "$B$9"
        term_abs = "$B$10"
        fx_abs = "$B$11"

        tracker.record(0, "Смета ОКР / НИР (разработка РКД литеры О, опытный образец, испытания ПМИ)")

        r_head = 12
        ws.write_string(r_head, 0, f"Статья затрат / Показатель эффективности ({cur})", fmts["th"])

        if not finalists:
            ws.write_string(r_head + 1, 0, "Нет финалистов для расчёта ТЭО.", fmts["text"])
            next_section_row = r_head + 4
        else:
            for j, fin in enumerate(finalists):
                col_i = 1 + j
                h_t = f"#{fin['rank']} {fin['name']}"
                ws.write_string(r_head, col_i, h_t, fmts["th"])
                tracker.record(col_i, h_t)

            r_ktu = 13
            r_s1 = 14
            capex_rows = [
                (15, "Приобретение оборудования, комплектующих и лицензий", "capex_purchase"),
                (16, "Доставка, таможенная очистка ЕАЭС и логистика", "capex_delivery"),
                (17, "Смета ОКР / НИР (РКД литеры 'О', опытный образец, испытания ПМИ)", "capex_nre"),
                (18, "Строительно-монтажные и пусконаладочные работы (СМР и ПНР)", "capex_integration"),
                (19, "Подготовка и аттестация персонала", "capex_training"),
            ]
            r_kv_net = 20
            r_vat = 21
            r_k_full = 22

            r_s2 = 23
            opex_rows = [
                (24, "Техническое обслуживание, сервис и ремонт", "opex_maintenance"),
                (25, "Расходные материалы и восполнение ЗИП", "opex_consumables"),
                (26, "Сопровождение ПО и продление лицензий", "opex_licenses"),
                (27, "Затраты на энергоносители / электроэнергию", "opex_energy"),
            ]
            r_c_yr = 28

            r_s3 = 29
            r_ben = 30
            r_salv = 31
            r_vc = 32
            r_pos = 33

            r_s4 = 34
            r_z_pr = 35
            r_pv_lcc = 36
            r_egod = 37
            r_ikach = 38

            r_s5 = 39
            r_depr = 40
            r_shield = 41
            r_cit_yr = 42
            r_cf_after = 43
            r_pv_after = 44
            r_chdd = 45
            r_chdd_ugt = 46
            r_vnd = 47
            r_id = 48
            r_tok = 49

            r_s6 = 50
            cf_horizon = min(int(teo["horizon_years"]), 30)
            r_cf_start = 51

            ws.write_string(r_ktu, 0, "Комплексный показатель тех. уровня К_ту (ГОСТ 2.116)", fmts["label"])
            ws.write_string(r_s1, 0, "1. Капитальные вложения и смета НИОКР (КВ, без НДС)", fmts["section"])
            for rr, lbl, _ in capex_rows:
                ws.write_string(rr, 0, lbl, fmts["text"])
            ws.write_string(r_kv_net, 0, "Сумма КВ и НИОКР (без НДС)", fmts["label"])
            ws.write_string(r_vat, 0, "Входной НДС РК по оборудованию, логистике и СМР", fmts["text"])
            ws.write_string(r_k_full, 0, "Полные капитальные вложения (K_полн)", fmts["label"])

            ws.write_string(r_s2, 0, "2. Текущие годовые эксплуатационные издержки (C_год)", fmts["section"])
            for rr, lbl, _ in opex_rows:
                ws.write_string(rr, 0, lbl, fmts["text"])
            ws.write_string(r_c_yr, 0, "Итого эксплуатационные издержки (C_год)", fmts["label"])

            ws.write_string(r_s3, 0, "3. Эффект от внедрения, внутристрановая ценность (ВЦ) и УГТ", fmts["section"])
            ws.write_string(r_ben, 0, "Валовой годовой экономический эффект", fmts["text"])
            ws.write_string(r_salv, 0, "Ликвидационная стоимость (или '-' вывод из эксплуатации)", fmts["text"])
            ws.write_string(r_vc, 0, "Доля внутристрановой ценности (ВЦ / СТ-KZ, %)", fmts["text"])
            ws.write_string(r_pos, 0, "Вероятность успешного внедрения по УГТ (PoS, %)", fmts["text"])

            ws.write_string(r_s4, 0, "4. Отраслевые показатели ГОСТ 2.116 и приведённые затраты", fmts["section"])
            ws.write_string(r_z_pr, 0, "Приведённые годовые затраты по ГОСТ (З_пр = C_год + E_н*K_полн)", fmts["label"])
            ws.write_string(r_pv_lcc, 0, "Дисконтированные совокупные затраты ЖЦ за N лет", fmts["label"])
            ws.write_string(r_egod, 0, "Расчётный годовой экономический эффект НИОКР (Э_год)", fmts["label"])
            ws.write_string(r_ikach, 0, "Интегральный показатель качества по ГОСТ 2.116 (I_кач)", fmts["label"])

            ws.write_string(r_s5, 0, "5. Эффективность инвестиций для РК после КПН и льготы НИОКР", fmts["section"])
            ws.write_string(r_depr, 0, "Годовая амортизация фиксированных активов (справочно)", fmts["text"])
            ws.write_string(r_shield, 0, "Налоговый щит НИОКР по НК РК (экономия по КПН в 1-й год)", fmts["text"])
            ws.write_string(r_cit_yr, 0, "Годовой КПН к уплате", fmts["text"])
            ws.write_string(r_cf_after, 0, "Чистый годовой операционный поток после КПН", fmts["label"])
            ws.write_string(r_pv_after, 0, "Приведённая сумма притоков после КПН", fmts["label"])
            ws.write_string(r_chdd, 0, "ЧДД (Чистый дисконтированный доход после КПН)", fmts["label"])
            ws.write_string(r_chdd_ugt, 0, "ЧДД с учётом риска УГТ (риск-скорректированный)", fmts["label"])
            ws.write_string(r_vnd, 0, "ВНД (Внутренняя норма доходности после КПН, %)", fmts["label"])
            ws.write_string(r_id, 0, "ИД (Индекс доходности инвестиций после КПН)", fmts["label"])
            ws.write_string(r_tok, 0, "Срок окупаемости простой после КПН (Т_ок, лет)", fmts["label"])

            ws.write_string(r_s6, 0, f"6. Посленалоговые денежные потоки по годам (t = 0..{cf_horizon} для ЧДД и ВНД)", fmts["section"])
            for t_yr in range(cf_horizon + 1):
                ws.write_string(
                    r_cf_start + t_yr,
                    0,
                    "Год 0 (Полные КВ K_полн)" if t_yr == 0 else f"Год {t_yr}",
                    fmts["text"],
                )

            base_fin_idx = next((idx for idx, f in enumerate(finalists) if f.get("is_baseline")), None)
            first_z_let = xl_col_to_name(1)
            last_z_let = xl_col_to_name(len(finalists))
            if base_fin_idx is not None:
                b_let = xl_col_to_name(1 + base_fin_idx)
                ref_z_expr = f"${b_let}${r_z_pr + 1}"
            else:
                ref_z_expr = f"AVERAGE(${first_z_let}${r_z_pr + 1}:${last_z_let}${r_z_pr + 1})"

            for j, fin in enumerate(finalists):
                c = 1 + j
                c_let = xl_col_to_name(c)
                for sr in (r_s1, r_s2, r_s3, r_s4, r_s5, r_s6):
                    ws.write_blank(sr, c, None, fmts["section"])

                k_ref = ktu_refs.get(fin["variant_id"])
                if k_ref:
                    ws.write_formula(r_ktu, c, f"={k_ref}", fmts["ratio_bold"], value=float(fin["k_tu"]))
                else:
                    ws.write_number(r_ktu, c, float(fin["k_tu"]), fmts["ratio_bold"])

                for rr, _, fld in capex_rows:
                    ws.write_number(rr, c, float(fin[fld]), fmts["money"])

                c_purch = f"{c_let}{capex_rows[0][0] + 1}"
                c_deliv = f"{c_let}{capex_rows[1][0] + 1}"
                c_nre = f"{c_let}{capex_rows[2][0] + 1}"
                c_integ = f"{c_let}{capex_rows[3][0] + 1}"
                c_train = f"{c_let}{capex_rows[4][0] + 1}"
                c_kv_net = f"{c_let}{r_kv_net + 1}"
                c_vat = f"{c_let}{r_vat + 1}"
                c_kfull = f"{c_let}{r_k_full + 1}"

                ws.write_formula(r_kv_net, c, f"=SUM({c_purch}:{c_train})", fmts["money_bold"], value=float(fin["capex_total"]))
                ws.write_formula(
                    r_vat,
                    c,
                    f"=({c_purch}+{c_deliv}+{c_integ})*({vat_abs}/100)",
                    fmts["money"],
                    value=float(fin["vat_amount"]),
                )
                ws.write_formula(
                    r_k_full,
                    c,
                    f"={c_kv_net}+IF({vat_rec_abs}=1,0,{c_vat})",
                    fmts["money_kpi"],
                    value=float(fin["capex_effective"]),
                )

                for rr, _, fld in opex_rows:
                    ws.write_number(rr, c, float(fin[fld]), fmts["money"])
                c_cyr = f"{c_let}{r_c_yr + 1}"
                ws.write_formula(
                    r_c_yr,
                    c,
                    f"=SUM({c_let}{opex_rows[0][0] + 1}:{c_let}{opex_rows[-1][0] + 1})",
                    fmts["money_bold"],
                    value=float(fin["opex_yearly"]),
                )

                ws.write_number(r_ben, c, float(fin["annual_benefit"]), fmts["money"])
                ws.write_number(r_salv, c, float(fin["salvage_value"]), fmts["money"])
                ws.write_number(r_vc, c, float(fin["local_content_pct"]), fmts["pct_num"])
                ws.write_number(r_pos, c, float(fin["pos_pct"]), fmts["pct_num"])

                c_ktu = f"{c_let}{r_ktu + 1}"
                c_ben = f"{c_let}{r_ben + 1}"
                c_salv = f"{c_let}{r_salv + 1}"
                c_pos = f"{c_let}{r_pos + 1}"
                c_zpr = f"{c_let}{r_z_pr + 1}"

                ws.write_formula(
                    r_z_pr,
                    c,
                    f"={c_cyr}+({r_abs}/100)*{c_kfull}",
                    fmts["money_kpi"],
                    value=float(fin["z_pr"]),
                )
                ws.write_formula(
                    r_pv_lcc,
                    c,
                    f"={c_kfull}+{ann_abs}*{c_cyr}-{term_abs}*{c_salv}",
                    fmts["money_bold"],
                    value=float(fin["pv_tco"]),
                )
                ws.write_formula(
                    r_egod,
                    c,
                    f"=({c_ben}-{c_cyr})-({r_abs}/100)*{c_kfull}",
                    fmts["money_kpi"],
                    value=float(fin["econ_effect_yearly"]),
                )
                ik_cached: float | str = float(fin["i_kach"]) if fin.get("i_kach") is not None else "—"
                ws.write_formula(
                    r_ikach,
                    c,
                    f'=IF({c_zpr}<=0,"—",IFERROR({c_ktu}*({ref_z_expr}/{c_zpr}),"—"))',
                    fmts["ratio_bold"],
                    value=ik_cached,
                )

                # Kazakhstan Tax & DCF Block
                c_depr = f"{c_let}{r_depr + 1}"
                c_shield = f"{c_let}{r_shield + 1}"
                c_cit = f"{c_let}{r_cit_yr + 1}"
                c_cfa = f"{c_let}{r_cf_after + 1}"
                c_pva = f"{c_let}{r_pv_after + 1}"

                ws.write_formula(
                    r_depr,
                    c,
                    f"=MAX(0,(({c_purch}+{c_deliv}+{c_integ}+IF({vat_rec_abs}=1,0,{c_vat}))-MAX(0,{c_salv}))/{n_abs})",
                    fmts["money"],
                    value=float(fin["annual_depreciation"]),
                )
                ws.write_formula(
                    r_shield,
                    c,
                    f"=IF({shield_abs}=1,({c_nre}+{c_train})*1.5*({cit_abs}/100),0)",
                    fmts["money"],
                    value=float(fin["niokr_tax_shield"]),
                )
                ws.write_formula(
                    r_cit_yr,
                    c,
                    f"=MAX(0,(({c_ben}-{c_cyr})-{c_depr})*({cit_abs}/100))",
                    fmts["money"],
                    value=float(fin["annual_cit"]),
                )
                ws.write_formula(
                    r_cf_after,
                    c,
                    f"=({c_ben}-{c_cyr})-{c_cit}",
                    fmts["money_bold"],
                    value=float(fin["net_effect_after_cit"]),
                )

                # Cash Flow rows t = 0..cf_horizon
                pv_terms: list[str] = []
                after_cfs = fin["after_tax_cash_flows"]
                for t_yr in range(cf_horizon + 1):
                    rr_cf = r_cf_start + t_yr
                    cf_val = float(after_cfs[t_yr]) if t_yr < len(after_cfs) else float(fin["net_effect_after_cit"])
                    if t_yr == 0:
                        ws.write_formula(rr_cf, c, f"=-{c_kfull}", fmts["money"], value=cf_val)
                    elif t_yr == 1 and cf_horizon == 1:
                        ws.write_formula(rr_cf, c, f"={c_cfa}+{c_shield}+{c_salv}", fmts["money"], value=cf_val)
                    elif t_yr == 1:
                        ws.write_formula(rr_cf, c, f"={c_cfa}+{c_shield}", fmts["money"], value=cf_val)
                    elif t_yr < cf_horizon:
                        ws.write_formula(rr_cf, c, f"={c_cfa}", fmts["money"], value=cf_val)
                    else:
                        ws.write_formula(rr_cf, c, f"={c_cfa}+{c_salv}", fmts["money"], value=cf_val)
                    if t_yr >= 1:
                        cf_cell = f"{c_let}{rr_cf + 1}"
                        pv_terms.append(f"{cf_cell}/POWER(1+{r_abs}/100,{t_yr})")

                ws.write_formula(
                    r_pv_after,
                    c,
                    f"={'+'.join(pv_terms)}" if pv_terms else "=0",
                    fmts["money_bold"],
                    value=float(fin["pv_inflows_after_cit"]),
                )
                ws.write_formula(
                    r_chdd,
                    c,
                    f"=-{c_kfull}+{c_pva}",
                    fmts["money_kpi"],
                    value=float(fin["chdd"]),
                )
                ws.write_formula(
                    r_chdd_ugt,
                    c,
                    f"=-{c_kfull}+IF({c_pva}>0,({c_pos}/100)*{c_pva},{c_pva})",
                    fmts["money_kpi"],
                    value=float(fin["chdd_ugt"]),
                )

                cf_rng = f"{c_let}{r_cf_start + 1}:{c_let}{r_cf_start + cf_horizon + 1}"
                vnd_cached: float | str = float(fin["vnd_pct"]) if fin["vnd_pct"] is not None else "—"
                ws.write_formula(
                    r_vnd,
                    c,
                    f'=IFERROR(IRR({cf_rng})*100,"—")',
                    fmts["pct_bold"],
                    value=vnd_cached,
                )

                id_cached: float | str = float(fin["id_index"]) if fin["id_index"] is not None else "—"
                ws.write_formula(
                    r_id,
                    c,
                    f'=IF({c_kfull}<=0,"—",IFERROR({c_pva}/{c_kfull},"—"))',
                    fmts["ratio_bold"],
                    value=id_cached,
                )

                tok_cached: float | str = (
                    float(fin["tok_simple"]) if fin["tok_simple"] is not None else "Не окупается"
                )
                ws.write_formula(
                    r_tok,
                    c,
                    f'=IF({c_cfa}<=0,"Не окупается",IFERROR(MAX(0,{c_kfull}-{c_shield})/{c_cfa},"Не окупается"))',
                    fmts["years_bold"],
                    value=tok_cached,
                )
                tracker.record(c, f"{fin['chdd']:,.2f} {cur}")

            # Section 7: Live Dual-Currency Summary ($ USD and ₸ KZT)
            r_s7 = r_cf_start + cf_horizon + 2
            ws.write_string(
                r_s7,
                0,
                "7. Бивалютная сводка ключевых показателей ($ USD и ₸ KZT по курсу)",
                fmts["section"],
            )
            dual_spec = [
                ("Полные капитальные вложения (K_полн)", r_k_full, "capex_effective"),
                ("Приведённые годовые затраты по ГОСТ (З_пр)", r_z_pr, "z_pr"),
                ("Годовой экономический эффект НИОКР (Э_год)", r_egod, "econ_effect_yearly"),
                ("ЧДД после КПН", r_chdd, "chdd"),
                ("ЧДД с учётом риска УГТ", r_chdd_ugt, "chdd_ugt"),
            ]
            for d_idx, (d_lbl, src_r, d_key) in enumerate(dual_spec):
                rr_usd = r_s7 + 1 + d_idx * 2
                rr_kzt = rr_usd + 1
                ws.write_string(rr_usd, 0, f"{d_lbl}, $ (USD)", fmts["label"])
                ws.write_string(rr_kzt, 0, f"{d_lbl}, ₸ (KZT)", fmts["label"])
                for j, fin in enumerate(finalists):
                    c = 1 + j
                    c_let = xl_col_to_name(c)
                    if d_idx == 0:
                        ws.write_blank(r_s7, c, None, fmts["section"])
                    src_cell = f"{c_let}{src_r + 1}"
                    dc = fin["dual_currency"]
                    if cur == "₸":
                        f_usd = f"=IFERROR({src_cell}/{fx_abs},0)"
                        f_kzt = f"={src_cell}"
                    else:
                        f_usd = f"={src_cell}"
                        f_kzt = f"={src_cell}*{fx_abs}"
                    ws.write_formula(rr_usd, c, f_usd, fmts["money_usd_kpi"], value=float(dc["usd"][d_key]))
                    ws.write_formula(rr_kzt, c, f_kzt, fmts["money_kzt_kpi"], value=float(dc["kzt"][d_key]))
                    tracker.record(c, f"{dc['kzt'][d_key]:,.2f} ₸")

            next_section_row = r_s7 + 1 + len(dual_spec) * 2 + 2

        # Risk matrix block
        ws.write_string(next_section_row, 0, "Ведомость технических и производственных рисков ОКР", fmts["title"])
        rk_head = next_section_row + 1
        rk_headers = [
            "Вариант исполнения",
            "Наименование и фактор риска",
            "Вероятность P (1-5)",
            "Влияние I (1-5)",
            "Индекс риска (P*I)",
            "Мера митигации",
        ]
        for ci, h in enumerate(rk_headers):
            ws.write_string(rk_head, ci, h, fmts["th"])
            tracker.record(ci, h)

        risks = analytics["risks"]
        if not risks:
            ws.write_string(rk_head + 1, 0, "Риски не зарегистрированы.", fmts["text"])
        else:
            for idx, rk in enumerate(risks):
                rr = rk_head + 1 + idx
                ws.write_string(rr, 0, rk["variant_name"], fmts["text"])
                ws.write_string(rr, 1, rk["description"], fmts["text"])
                ws.write_number(rr, 2, int(rk["probability"]), fmts["int"])
                ws.write_number(rr, 3, int(rk["impact"]), fmts["int"])
                p_cell = xl_rowcol_to_cell(rr, 2)
                i_cell = xl_rowcol_to_cell(rr, 3)
                ws.write_formula(rr, 4, f"={p_cell}*{i_cell}", fmts["int"], value=int(rk["risk_index"]))
                ws.write_string(rr, 5, rk["mitigation"] or "—", fmts["text"])

        tracker.apply(ws)

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import openpyxl
import pypdf
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.database import Base, get_db
from app.main import app
from app.routers.settings import ensure_default_settings
from app.seed import ensure_demo_seed


def _find_study_id(studies: list[dict], methodology: str) -> int:
    match = next((s for s in studies if s["methodology"] == methodology), None)
    assert match is not None, f"Study with methodology={methodology} not found"
    return int(match["id"])


@pytest.fixture()
async def client(tmp_path: Path):
    db_file = tmp_path / "test_rd.db"
    test_engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}", future=True)
    TestSession = async_sessionmaker(bind=test_engine, class_=AsyncSession, expire_on_commit=False)

    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with TestSession() as s:
        await ensure_default_settings(s)
        await ensure_demo_seed(s)

    async def _override_get_db():
        async with TestSession() as session:
            yield session

    app.dependency_overrides[get_db] = _override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac

    app.dependency_overrides.clear()
    await test_engine.dispose()


async def test_demo_seed_and_crud_flow(client: AsyncClient) -> None:
    # 1. Verify global settings default to GOST / Kazakhstan ('gost_kz', '$' default with USD/KZT rate)
    cfg_resp = await client.get("/api/settings")
    assert cfg_resp.status_code == 200
    cfg = cfg_resp.json()
    assert cfg["default_methodology"] == "gost_kz"
    assert cfg["default_currency"] == "$"
    assert cfg["default_exchange_rate_kzt"] == pytest.approx(500.0)

    # 2. Verify studies list has GOST/KZ study first (default active, '$' + ₸) + INCOSE VSLAM study
    resp = await client.get("/api/studies")
    assert resp.status_code == 200
    studies = resp.json()
    assert len(studies) == 2
    assert studies[0]["methodology"] == "gost_kz"
    assert studies[0]["currency"] == "$"

    # Creating a brand-new study without specifying methodology must inherit 'gost_kz' & '$'
    new_st_resp = await client.post("/api/studies", json={"title": "Новая ОКР по ГОСТ РК"})
    assert new_st_resp.status_code == 201
    new_st = new_st_resp.json()
    assert new_st["study"]["methodology"] == "gost_kz"
    assert new_st["study"]["currency"] == "$"
    assert new_st["study"]["exchange_rate_kzt"] == pytest.approx(500.0)

    study_id = _find_study_id(studies, "incose")

    detail_resp = await client.get(f"/api/studies/{study_id}")
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert detail["summary"]["total_variants"] == 8
    assert detail["summary"]["passed_count"] == 5
    assert detail["summary"]["rejected_count"] == 3
    assert detail["summary"]["weights_valid"] is True

    # Test formula injection string + special Typst characters in a new variant
    inj_resp = await client.post(
        f"/api/studies/{study_id}/variants",
        json={
            "name": "=CMD|' /C calc'!A0 # $ * _ \\ < > [test]",
            "vendor": "+Vendor@Corp",
            "trl": 7,
            "source_url": "https://example.org/very/long/datasheet/path/sensor?v=1&x=2",
            "notes": "Спецсимволы: ₸ ₽ € $ ≤ ≥ ° #heading *bold* $math$",
            "values": {
                "weight": 200,
                "power_w": 10,
                "price": 700,
                "drift_pct": 0.9,
                "fps": 50,
                "temp_min": -15,
                "sdk_stack": "ROS2",
            },
        },
    )
    assert inj_resp.status_code == 201
    updated = inj_resp.json()
    assert updated["summary"]["total_variants"] == 9

    # Test circular formula rejection with HTTP 422
    bad_cols = [
        {
            "key": "a",
            "label": "A",
            "data_type": "formula",
            "unit": "",
            "formula_expr": "={b}+1",
        },
        {
            "key": "b",
            "label": "B",
            "data_type": "formula",
            "unit": "",
            "formula_expr": "={a}+1",
        },
    ]
    cyc_resp = await client.put(f"/api/studies/{study_id}/columns", json={"columns": bad_cols})
    assert cyc_resp.status_code == 422
    assert "циклическая ссылка" in cyc_resp.json()["detail"].lower()


async def test_excel_full_package_and_selective_export_integrity(client: AsyncClient) -> None:
    studies = (await client.get("/api/studies")).json()
    study_id = _find_study_id(studies, "incose")

    # Add formula-injection candidate and switch currency to Tenge ₸ to verify currency & injection guards
    await client.patch(f"/api/studies/{study_id}", json={"currency": "₸"})
    await client.post(
        f"/api/studies/{study_id}/variants",
        json={
            "name": "=SUM(1,2)",
            "vendor": "@EvilVendor",
            "trl": 8,
            "values": {"weight": 190, "power_w": 10, "price": 800, "drift_pct": 0.7, "fps": 60, "temp_min": -15},
        },
    )

    # 1. Full 5-sheet Excel export
    exp_resp = await client.post(
        f"/api/studies/{study_id}/export",
        json={"scope": "full", "format": "xlsx", "auto_include_dependencies": True},
    )
    assert exp_resp.status_code == 200
    assert "filename*=UTF-8''" in exp_resp.headers["content-disposition"]
    raw_xlsx = exp_resp.content
    assert zipfile.is_zipfile(io.BytesIO(raw_xlsx))

    wb_formulas = openpyxl.load_workbook(io.BytesIO(raw_xlsx), data_only=False)
    wb_values = openpyxl.load_workbook(io.BytesIO(raw_xlsx), data_only=True)

    expected_sheets = [
        "1_Паспорт",
        "2_База_вариантов",
        "3_Trade_Study",
        "4_ТЭО_и_Риски",
        "5_Отсеянные",
    ]
    assert wb_formulas.sheetnames == expected_sheets
    for s_name in wb_formulas.sheetnames:
        assert len(s_name) <= 31

    ws_var_f = wb_formulas["2_База_вариантов"]
    ws_var_v = wb_values["2_База_вариантов"]

    # Check formula injection protection: '=SUM(1,2)' must be stored as string 's', NOT formula 'f'
    inj_cells = [
        ws_var_f.cell(row=r, column=2)
        for r in range(4, ws_var_f.max_row + 1)
        if ws_var_f.cell(row=r, column=2).value == "=SUM(1,2)"
    ]
    assert len(inj_cells) == 1
    assert inj_cells[0].data_type == "s"

    # Check unit formatting on 'weight' (column 6) and live formula + cached value on 'eff_fps_w' (column 12)
    weight_cell = ws_var_f.cell(row=4, column=6)
    assert isinstance(weight_cell.value, (int, float))
    assert "г" in weight_cell.number_format

    formula_cell_f = ws_var_f.cell(row=4, column=12)
    formula_cell_v = ws_var_v.cell(row=4, column=12)
    assert isinstance(formula_cell_f.value, str) and formula_cell_f.value.startswith("=IF(COUNT(")
    assert ";" not in formula_cell_f.value
    assert isinstance(formula_cell_v.value, (int, float))  # Cached value written!

    # Check live cross-sheet formulas on 3_Trade_Study & 4_ТЭО_и_Риски
    ws_ts_f = wb_formulas["3_Trade_Study"]
    assert "SUMPRODUCT" in str(ws_ts_f["D6"].value)
    assert "'2_База_вариантов'!" in str(ws_ts_f["E6"].value)

    ws_teo_f = wb_formulas["4_ТЭО_и_Риски"]
    assert "'1_Паспорт'!" in str(ws_teo_f["B3"].value)
    assert "'1_Паспорт'!" in str(ws_teo_f["B4"].value)
    teo_formulas_dump = "\n".join(
        str(ws_teo_f.cell(row=r, column=2).value or "")
        for r in range(1, ws_teo_f.max_row + 1)
    )
    assert "IRR(" in teo_formulas_dump
    assert "POWER(" in teo_formulas_dump

    # 2. Selective export WITHOUT auto_include_dependencies:
    # Select only formula column 'eff_fps_w' while excluding 'fps' and 'power_w' -> must NOT emit broken formula, must write static number + comment
    sel_resp = await client.post(
        f"/api/studies/{study_id}/export",
        json={
            "scope": "variants",
            "format": "xlsx",
            "selected_keys": ["eff_fps_w"],
            "auto_include_dependencies": False,
        },
    )
    assert sel_resp.status_code == 200
    wb_sel = openpyxl.load_workbook(io.BytesIO(sel_resp.content), data_only=False)
    ws_sel = wb_sel["База_вариантов"]
    fallback_cell = ws_sel.cell(row=4, column=6)
    assert isinstance(fallback_cell.value, (int, float))
    assert fallback_cell.comment is not None
    assert "Вычисленное значение" in fallback_cell.comment.text


async def test_typst_pdf_export_cyrillic_tenge_and_wide_table_adaptation(
    client: AsyncClient,
) -> None:
    studies = (await client.get("/api/studies")).json()
    study_id = _find_study_id(studies, "incose")

    # Set Tenge currency and add variant with Typst markup special characters
    await client.patch(f"/api/studies/{study_id}", json={"currency": "₸"})
    await client.post(
        f"/api/studies/{study_id}/variants",
        json={
            "name": "Сенсор #1 $100 *Pro* _v2_ <alpha> {beta} \\backslash",
            "vendor": "ТОО «КазРоботикс»",
            "trl": 8,
            "source_url": "https://kazrobotics.example.kz/catalog/vslam/module-x100-ultra-long-url",
            "values": {"weight": 180, "power_w": 9, "price": 900, "drift_pct": 0.6, "fps": 60, "temp_min": -20},
        },
    )

    pdf_resp = await client.post(
        f"/api/studies/{study_id}/export",
        json={"scope": "full", "format": "pdf", "pdf_orientation": "auto"},
    )
    assert pdf_resp.status_code == 200
    pdf_bytes = pdf_resp.content
    assert pdf_bytes.startswith(b"%PDF-")

    reader = pypdf.PdfReader(io.BytesIO(pdf_bytes))
    assert len(reader.pages) >= 2

    # 9 dynamic columns (> 6) in 'auto' mode must produce Landscape A4 (width > height)
    first_box = reader.pages[0].mediabox
    assert float(first_box.width) > float(first_box.height)

    full_text = "\n".join(page.extract_text() or "" for page in reader.pages)
    assert "Выбор VSLAM-модуля" in full_text
    assert "₸" in full_text
    assert "КазРоботикс" in full_text
    assert "Deal-breakers" in full_text
    assert "rNPV" in full_text
    assert "IRR" in full_text
    assert "Парето" in full_text

    # Portrait export with <= 3 selected columns
    port_resp = await client.post(
        f"/api/studies/{study_id}/export",
        json={
            "scope": "variants",
            "format": "pdf",
            "selected_keys": ["weight", "price"],
            "pdf_orientation": "auto",
        },
    )
    assert port_resp.status_code == 200
    port_reader = pypdf.PdfReader(io.BytesIO(port_resp.content))
    p_box = port_reader.pages[0].mediabox
    assert float(p_box.height) > float(p_box.width)


async def test_static_offline_assets_and_wide_pdf_chunking(client: AsyncClient) -> None:
    # Verify offline frontend & AG Grid vendor bundle serve cleanly without CDN
    for url in ("/", "/api/health", "/static/js/app.js", "/static/css/styles.css", "/static/vendor/ag-grid-community.min.js"):
        r = await client.get(url)
        assert r.status_code == 200
    index_html = (await client.get("/")).text
    assert "cdn." not in index_html.lower()
    assert "/static/vendor/ag-grid-community.min.js" in index_html

    # Clone study and add 15 columns (> 11) to verify wide PDF automatic chunking
    studies = (await client.get("/api/studies")).json()
    cloned = (await client.post(f"/api/studies/{studies[0]['id']}/clone")).json()
    cid = cloned["study"]["id"]

    many_cols = [
        {
            "key": f"m_{i}",
            "label": f"Параметр {i}",
            "data_type": "number",
            "unit": "ед",
            "limit_op": "none",
            "warn_margin_pct": 10.0,
            "is_scoring": i <= 8,
            "score_direction": "max",
            "weight_pct": 12.5 if i <= 8 else 0.0,
        }
        for i in range(1, 15)
    ]
    put_r = await client.put(f"/api/studies/{cid}/columns", json={"columns": many_cols})
    assert put_r.status_code == 200

    pdf_r = await client.post(
        f"/api/studies/{cid}/export",
        json={"scope": "full", "format": "pdf", "pdf_orientation": "auto"},
    )
    assert pdf_r.status_code == 200
    assert pdf_r.content.startswith(b"%PDF-")
    text = "\n".join(p.extract_text() or "" for p in pypdf.PdfReader(io.BytesIO(pdf_r.content)).pages)
    assert "секция 1 из" in text
    assert "секция 2 из" in text


async def test_gost_kz_full_excel_and_pdf_732_export(client: AsyncClient) -> None:
    studies = (await client.get("/api/studies")).json()
    gost_id = _find_study_id(studies, "gost_kz")

    detail = (await client.get(f"/api/studies/{gost_id}")).json()
    assert detail["study"]["methodology"] == "gost_kz"
    assert detail["study"]["currency"] == "$"
    assert detail["study"]["exchange_rate_kzt"] == pytest.approx(500.0)
    assert detail["trade_study"]["baseline"]["variant_id"] is not None
    top_fin = detail["teo"]["finalists"][0]
    assert top_fin["dual_currency"]["kzt"]["capex_effective"] == pytest.approx(
        top_fin["dual_currency"]["usd"]["capex_effective"] * 500.0
    )

    # 1. GOST / Kazakhstan Excel workbook verification (including Section 7 dual-currency $ and ₸)
    xlsx_resp = await client.post(
        f"/api/studies/{gost_id}/export",
        json={"scope": "full", "format": "xlsx"},
    )
    assert xlsx_resp.status_code == 200
    assert zipfile.is_zipfile(io.BytesIO(xlsx_resp.content))

    wb_f = openpyxl.load_workbook(io.BytesIO(xlsx_resp.content), data_only=False)
    wb_v = openpyxl.load_workbook(io.BytesIO(xlsx_resp.content), data_only=True)
    assert wb_f.sheetnames == [
        "1_Паспорт_НИОКР",
        "2_База_вариантов",
        "3_Карта_тех_уровня",
        "4_Смета_и_ТЭО_РК",
        "5_Протокол_отсева",
    ]
    ws_ktu = wb_f["3_Карта_тех_уровня"]
    assert "SUMPRODUCT" in str(ws_ktu["D7"].value)
    assert isinstance(wb_v["3_Карта_тех_уровня"]["D7"].value, (int, float))

    ws_teo_kz = wb_f["4_Смета_и_ТЭО_РК"]
    teo_labels_dump = "\n".join(
        str(ws_teo_kz.cell(row=r, column=1).value or "")
        for r in range(1, ws_teo_kz.max_row + 1)
    )
    teo_dump = "\n".join(
        str(ws_teo_kz.cell(row=r, column=2).value or "")
        for r in range(1, ws_teo_kz.max_row + 1)
    )
    assert "Бивалютная сводка" in teo_labels_dump
    assert "'1_Паспорт_НИОКР'!" in teo_dump
    assert "$B$11" in teo_dump  # Live USD/KZT FX conversion formula
    assert "IRR(" in teo_dump

    # 2. GOST 7.32-2017 & GOST 2.116-84 PDF report verification (both $ and ₸ rendered)
    pdf_resp = await client.post(
        f"/api/studies/{gost_id}/export",
        json={"scope": "full", "format": "pdf", "pdf_orientation": "auto"},
    )
    assert pdf_resp.status_code == 200
    assert pdf_resp.content.startswith(b"%PDF-")

    reader = pypdf.PdfReader(io.BytesIO(pdf_resp.content))
    assert len(reader.pages) >= 3  # Dedicated GOST 7.32 title page + main report + appendices
    full_text = "\n".join(page.extract_text() or "" for page in reader.pages)
    assert "УТВЕРЖДАЮ" in full_text
    assert "РЕФЕРАТ" in full_text
    assert "ГОСТ 7.32-2017" in full_text
    assert "ГОСТ 2.116-84" in full_text
    assert "Внутристрановая ценность" in full_text or "ВНУТРИСТРАНОВАЯ ЦЕННОСТЬ" in full_text
    assert "ЧДД" in full_text
    assert "$" in full_text
    assert "₸" in full_text

    # 3. Verify currency switch $ -> ₸ with rescale_teo_on_currency_change=True preserves exact USD & KZT dual figures
    usd_before = top_fin["dual_currency"]["usd"]["chdd"]
    kzt_before = top_fin["dual_currency"]["kzt"]["chdd"]
    sw_resp = await client.patch(
        f"/api/studies/{gost_id}",
        json={"currency": "₸", "rescale_teo_on_currency_change": True},
    )
    assert sw_resp.status_code == 200
    sw_data = sw_resp.json()
    assert sw_data["study"]["currency"] == "₸"
    sw_top = sw_data["teo"]["finalists"][0]
    assert sw_top["chdd"] == pytest.approx(kzt_before, abs=1.0)
    assert sw_top["dual_currency"]["usd"]["chdd"] == pytest.approx(usd_before, abs=0.05)



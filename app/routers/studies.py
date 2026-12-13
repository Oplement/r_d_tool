from __future__ import annotations

import json
import math
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import get_db
from app.engine.analytics import compute_study_analytics
from app.engine.formulas import FormulaError, parse_formula, validate_and_sort_columns
from app.models import RiskEntry, Study, StudyColumn, TeoEntry, Variant, utcnow
from app.routers.settings import ensure_default_settings
from app.schemas import (
    ColumnsBatchUpdate,
    RiskCreate,
    RiskUpdate,
    StudyCreate,
    StudySummaryOut,
    StudyUpdate,
    TeoUpsert,
    VariantCreate,
    VariantUpdate,
)

router = APIRouter(prefix="/api/studies", tags=["studies"])


async def load_full_study(db: AsyncSession, study_id: int) -> Study:
    stmt = (
        select(Study)
        .where(Study.id == study_id)
        .options(
            selectinload(Study.columns),
            selectinload(Study.variants),
            selectinload(Study.teo_entries),
            selectinload(Study.risk_entries),
        )
        .execution_options(populate_existing=True)
    )
    res = await db.execute(stmt)
    study = res.scalar_one_or_none()
    if study is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Исследование не найдено")
    return study


@router.get("", response_model=list[StudySummaryOut])
async def list_studies(db: AsyncSession = Depends(get_db)) -> list[Study]:
    res = await db.execute(select(Study).order_by(Study.updated_at.desc(), Study.id.desc()))
    return list(res.scalars().all())


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_study(payload: StudyCreate, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    cfg = await ensure_default_settings(db)
    meth = payload.methodology or cfg.default_methodology or "gost_kz"
    default_cur = cfg.default_currency or "$"
    default_disc = (
        cfg.default_discount_rate_pct
        if meth == cfg.default_methodology
        else (14.0 if meth == "gost_kz" else 12.0)
    )

    study = Study(
        title=payload.title.strip(),
        goal=payload.goal.strip(),
        author=payload.author.strip(),
        methodology=meth,
        baseline_variant_id=payload.baseline_variant_id,
        topic_code=(payload.topic_code or "").strip(),
        udk_code=(payload.udk_code or "").strip(),
        org_name=(payload.org_name if payload.org_name is not None else cfg.default_org_name).strip(),
        approver_info=(
            payload.approver_info if payload.approver_info is not None else cfg.default_approver_info
        ).strip(),
        funding_source=payload.funding_source or cfg.default_funding_source or "own",
        currency=(payload.currency or default_cur).strip(),
        exchange_rate_kzt=(
            payload.exchange_rate_kzt
            if payload.exchange_rate_kzt is not None
            else (cfg.default_exchange_rate_kzt or 500.0)
        ),
        horizon_years=payload.horizon_years or cfg.default_horizon_years or 5,
        discount_rate_pct=(
            payload.discount_rate_pct if payload.discount_rate_pct is not None else default_disc
        ),
        cit_rate_pct=(
            payload.cit_rate_pct if payload.cit_rate_pct is not None else cfg.default_cit_rate_pct
        ),
        vat_rate_pct=(
            payload.vat_rate_pct if payload.vat_rate_pct is not None else cfg.default_vat_rate_pct
        ),
        vat_recoverable=(
            payload.vat_recoverable
            if payload.vat_recoverable is not None
            else cfg.default_vat_recoverable
        ),
        niokr_tax_incentive=(
            payload.niokr_tax_incentive
            if payload.niokr_tax_incentive is not None
            else cfg.default_niokr_tax_incentive
        ),
    )
    study.finalist_ids = payload.finalist_ids
    db.add(study)
    await db.flush()

    # Add sensible starter columns so a brand-new study is immediately usable
    starter_cols = [
        StudyColumn(
            study_id=study.id,
            order_index=0,
            key="price",
            label="Стоимость",
            data_type="number",
            unit=study.currency,
            limit_op="none",
            warn_margin_pct=10.0,
            is_scoring=True,
            score_direction="min",
            weight_pct=50.0,
        ),
        StudyColumn(
            study_id=study.id,
            order_index=1,
            key="performance",
            label="Производительность",
            data_type="number",
            unit="ед.",
            limit_op="none",
            warn_margin_pct=10.0,
            is_scoring=True,
            score_direction="max",
            weight_pct=50.0,
        ),
    ]
    db.add_all(starter_cols)
    await db.commit()

    loaded = await load_full_study(db, study.id)
    return compute_study_analytics(loaded)


@router.post("/{study_id}/clone", status_code=status.HTTP_201_CREATED)
async def clone_study(study_id: int, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    src = await load_full_study(db, study_id)
    cloned = Study(
        title=f"{src.title} (копия)"[:255],
        goal=src.goal,
        author=src.author,
        methodology=src.methodology,
        topic_code=src.topic_code,
        udk_code=src.udk_code,
        org_name=src.org_name,
        approver_info=src.approver_info,
        funding_source=src.funding_source,
        currency=src.currency,
        exchange_rate_kzt=src.exchange_rate_kzt,
        horizon_years=src.horizon_years,
        discount_rate_pct=src.discount_rate_pct,
        cit_rate_pct=src.cit_rate_pct,
        vat_rate_pct=src.vat_rate_pct,
        vat_recoverable=src.vat_recoverable,
        niokr_tax_incentive=src.niokr_tax_incentive,
        finalist_ids_json="[]",
    )
    db.add(cloned)
    await db.flush()

    for c in src.columns:
        db.add(
            StudyColumn(
                study_id=cloned.id,
                order_index=c.order_index,
                key=c.key,
                label=c.label,
                data_type=c.data_type,
                unit=c.unit,
                formula_expr=c.formula_expr,
                limit_op=c.limit_op,
                limit_min=c.limit_min,
                limit_max=c.limit_max,
                warn_margin_pct=c.warn_margin_pct,
                is_scoring=c.is_scoring,
                score_direction=c.score_direction,
                weight_pct=c.weight_pct,
            )
        )

    old_to_new_var: dict[int, Variant] = {}
    for v in src.variants:
        nv = Variant(
            study_id=cloned.id,
            name=v.name,
            vendor=v.vendor,
            trl=v.trl,
            source_url=v.source_url,
            notes=v.notes,
            values_json=v.values_json,
        )
        db.add(nv)
        old_to_new_var[v.id] = nv
    await db.flush()

    if src.baseline_variant_id and src.baseline_variant_id in old_to_new_var:
        cloned.baseline_variant_id = old_to_new_var[src.baseline_variant_id].id

    if src.finalist_ids:
        cloned.finalist_ids = [
            old_to_new_var[oid].id for oid in src.finalist_ids if oid in old_to_new_var
        ]

    for t in src.teo_entries:
        if t.variant_id in old_to_new_var:
            db.add(
                TeoEntry(
                    study_id=cloned.id,
                    variant_id=old_to_new_var[t.variant_id].id,
                    capex_purchase=t.capex_purchase,
                    capex_delivery=t.capex_delivery,
                    capex_nre=t.capex_nre,
                    capex_integration=t.capex_integration,
                    capex_training=t.capex_training,
                    opex_maintenance=t.opex_maintenance,
                    opex_consumables=t.opex_consumables,
                    opex_licenses=t.opex_licenses,
                    opex_energy=t.opex_energy,
                    annual_benefit=t.annual_benefit,
                    salvage_value=t.salvage_value,
                    pos_pct=t.pos_pct,
                    local_content_pct=t.local_content_pct,
                )
            )

    for r in src.risk_entries:
        if r.variant_id in old_to_new_var:
            db.add(
                RiskEntry(
                    study_id=cloned.id,
                    variant_id=old_to_new_var[r.variant_id].id,
                    description=r.description,
                    probability=r.probability,
                    impact=r.impact,
                    mitigation=r.mitigation,
                )
            )

    await db.commit()
    loaded = await load_full_study(db, cloned.id)
    return compute_study_analytics(loaded)


@router.get("/{study_id}")
async def get_study(study_id: int, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    study = await load_full_study(db, study_id)
    return compute_study_analytics(study)


@router.patch("/{study_id}")
async def update_study(
    study_id: int, payload: StudyUpdate, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    study = await load_full_study(db, study_id)
    if payload.title is not None:
        study.title = payload.title.strip()
    if payload.goal is not None:
        study.goal = payload.goal
    if payload.author is not None:
        study.author = payload.author.strip()
    if payload.methodology is not None:
        study.methodology = payload.methodology
    if payload.clear_baseline_variant:
        study.baseline_variant_id = None
    elif payload.baseline_variant_id is not None:
        study.baseline_variant_id = payload.baseline_variant_id
    if payload.topic_code is not None:
        study.topic_code = payload.topic_code.strip()
    if payload.udk_code is not None:
        study.udk_code = payload.udk_code.strip()
    if payload.org_name is not None:
        study.org_name = payload.org_name.strip()
    if payload.approver_info is not None:
        study.approver_info = payload.approver_info.strip()
    if payload.funding_source is not None:
        study.funding_source = payload.funding_source
    if payload.exchange_rate_kzt is not None:
        study.exchange_rate_kzt = payload.exchange_rate_kzt
    if payload.currency is not None:
        old_cur = study.currency
        new_cur = payload.currency.strip()
        if payload.rescale_teo_on_currency_change and old_cur != new_cur:
            fx = float(study.exchange_rate_kzt or 500.0)
            factor: float | None = None
            if old_cur == "$" and new_cur == "₸":
                factor = fx
            elif old_cur == "₸" and new_cur == "$" and fx > 0:
                factor = 1.0 / fx
            if factor is not None:
                money_fields = (
                    "capex_purchase",
                    "capex_delivery",
                    "capex_nre",
                    "capex_integration",
                    "capex_training",
                    "opex_maintenance",
                    "opex_consumables",
                    "opex_licenses",
                    "opex_energy",
                    "annual_benefit",
                    "salvage_value",
                )
                for teo_row in study.teo_entries:
                    for mf in money_fields:
                        cur_val = float(getattr(teo_row, mf) or 0.0)
                        setattr(teo_row, mf, round(cur_val * factor, 2))
        study.currency = new_cur
    if payload.horizon_years is not None:
        study.horizon_years = payload.horizon_years
    if payload.discount_rate_pct is not None:
        study.discount_rate_pct = payload.discount_rate_pct
    if payload.cit_rate_pct is not None:
        study.cit_rate_pct = payload.cit_rate_pct
    if payload.vat_rate_pct is not None:
        study.vat_rate_pct = payload.vat_rate_pct
    if payload.vat_recoverable is not None:
        study.vat_recoverable = payload.vat_recoverable
    if payload.niokr_tax_incentive is not None:
        study.niokr_tax_incentive = payload.niokr_tax_incentive
    if payload.finalist_ids is not None:
        study.finalist_ids = payload.finalist_ids
    study.updated_at = utcnow()
    await db.commit()
    loaded = await load_full_study(db, study_id)
    return compute_study_analytics(loaded)


@router.delete("/{study_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_study(study_id: int, db: AsyncSession = Depends(get_db)) -> None:
    study = await load_full_study(db, study_id)
    await db.delete(study)
    await db.commit()


class FormulaValidationRequest(BaseModel):
    formula_expr: str
    available_keys: list[str] | None = None


@router.post("/{study_id}/formulas/validate")
async def validate_formula_endpoint(
    study_id: int, payload: FormulaValidationRequest, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    study = await load_full_study(db, study_id)
    try:
        _, deps = parse_formula(payload.formula_expr)
    except FormulaError as exc:
        return {"valid": False, "error": str(exc), "dependencies": []}

    allowed = set(payload.available_keys) if payload.available_keys is not None else {
        c.key for c in study.columns if c.data_type in ("number", "formula")
    } | {"trl"}

    missing = [d for d in deps if d not in allowed]
    if missing:
        return {
            "valid": False,
            "error": f"Недоступные или текстовые столбцы в формуле: {', '.join(missing)}",
            "dependencies": deps,
        }
    return {"valid": True, "error": None, "dependencies": deps}


@router.put("/{study_id}/columns")
async def replace_study_columns(
    study_id: int, payload: ColumnsBatchUpdate, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    study = await load_full_study(db, study_id)

    seen_keys: set[str] = set()
    for c in payload.columns:
        if c.key in seen_keys:
            raise HTTPException(
                status_code=422,
                detail=f"Дублирующийся технический ключ столбца: '{c.key}'",
            )
        seen_keys.add(c.key)

    col_dicts = [c.model_dump() for c in payload.columns]
    try:
        validate_and_sort_columns(col_dicts)
    except FormulaError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc

    # Track key renames by column id so variant values are preserved
    old_id_to_key = {c.id: c.key for c in study.columns}
    key_renames: dict[str, str] = {}
    for c in payload.columns:
        if c.id is not None and c.id in old_id_to_key:
            old_key = old_id_to_key[c.id]
            if old_key != c.key:
                key_renames[old_key] = c.key

    if key_renames:
        for var in study.variants:
            vals = var.values_dict
            changed = False
            for old_k, new_k in key_renames.items():
                if old_k in vals and new_k not in vals:
                    vals[new_k] = vals.pop(old_k)
                    changed = True
            if changed:
                var.values_dict = vals

    # Replace columns cleanly
    study.columns.clear()
    await db.flush()

    for idx, c in enumerate(payload.columns):
        study.columns.append(
            StudyColumn(
                study_id=study.id,
                order_index=idx,
                key=c.key,
                label=c.label.strip(),
                data_type=c.data_type,
                unit=c.unit.strip(),
                formula_expr=c.formula_expr.strip() if c.formula_expr else None,
                limit_op=c.limit_op or "none",
                limit_min=c.limit_min,
                limit_max=c.limit_max,
                warn_margin_pct=c.warn_margin_pct,
                is_scoring=c.is_scoring,
                score_direction=c.score_direction,
                weight_pct=c.weight_pct,
            )
        )

    study.updated_at = utcnow()
    await db.commit()
    loaded = await load_full_study(db, study_id)
    return compute_study_analytics(loaded)


def _sanitize_variant_values(
    raw_values: dict[str, Any], columns: list[StudyColumn], existing: dict[str, Any] | None = None
) -> dict[str, Any]:
    merged = dict(existing or {})
    col_map = {c.key: c for c in columns}
    for k, v in raw_values.items():
        col = col_map.get(k)
        if col is None:
            continue
        if col.data_type == "formula":
            continue
        if col.data_type == "text":
            merged[k] = "" if v is None else str(v)
        elif col.data_type == "number":
            if v is None or v == "" or isinstance(v, bool):
                merged[k] = None
            else:
                if isinstance(v, str):
                    v = v.strip().replace(",", ".")
                if v == "":
                    merged[k] = None
                else:
                    try:
                        fv = float(v)
                    except (ValueError, TypeError) as exc:
                        raise HTTPException(
                            status_code=422,
                            detail=f"Некорректное числовое значение в столбце '{col.label}': {v}",
                        ) from exc
                    if not math.isfinite(fv):
                        raise HTTPException(
                            status_code=422,
                            detail=f"Значение в столбце '{col.label}' должно быть конечным числом",
                        )
                    merged[k] = fv
    return merged


@router.post("/{study_id}/variants", status_code=status.HTTP_201_CREATED)
async def create_variant(
    study_id: int, payload: VariantCreate, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    study = await load_full_study(db, study_id)
    clean_vals = _sanitize_variant_values(payload.values, study.columns)
    var = Variant(
        study_id=study.id,
        name=payload.name.strip(),
        vendor=payload.vendor.strip(),
        trl=payload.trl,
        source_url=payload.source_url.strip(),
        notes=payload.notes,
        values_json=json.dumps(clean_vals, ensure_ascii=False),
    )
    db.add(var)
    study.updated_at = utcnow()
    await db.commit()
    loaded = await load_full_study(db, study_id)
    return compute_study_analytics(loaded)


@router.patch("/{study_id}/variants/{variant_id}")
async def update_variant(
    study_id: int,
    variant_id: int,
    payload: VariantUpdate,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    study = await load_full_study(db, study_id)
    var = next((v for v in study.variants if v.id == variant_id), None)
    if var is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Вариант не найден")

    if payload.name is not None:
        var.name = payload.name.strip()
    if payload.vendor is not None:
        var.vendor = payload.vendor.strip()
    if payload.clear_trl:
        var.trl = None
    elif payload.trl is not None:
        var.trl = payload.trl
    if payload.source_url is not None:
        var.source_url = payload.source_url.strip()
    if payload.notes is not None:
        var.notes = payload.notes
    if payload.values is not None:
        var.values_dict = _sanitize_variant_values(payload.values, study.columns, var.values_dict)

    study.updated_at = utcnow()
    await db.commit()
    loaded = await load_full_study(db, study_id)
    return compute_study_analytics(loaded)


@router.post("/{study_id}/variants/{variant_id}/duplicate", status_code=status.HTTP_201_CREATED)
async def duplicate_variant(
    study_id: int, variant_id: int, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    study = await load_full_study(db, study_id)
    src = next((v for v in study.variants if v.id == variant_id), None)
    if src is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Вариант не найден")

    dup = Variant(
        study_id=study.id,
        name=f"{src.name} (копия)"[:255],
        vendor=src.vendor,
        trl=src.trl,
        source_url=src.source_url,
        notes=src.notes,
        values_json=src.values_json,
    )
    db.add(dup)
    study.updated_at = utcnow()
    await db.commit()
    loaded = await load_full_study(db, study_id)
    return compute_study_analytics(loaded)


@router.delete("/{study_id}/variants/{variant_id}")
async def delete_variant(
    study_id: int, variant_id: int, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    study = await load_full_study(db, study_id)
    var = next((v for v in study.variants if v.id == variant_id), None)
    if var is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Вариант не найден")

    if variant_id in study.finalist_ids:
        study.finalist_ids = [vid for vid in study.finalist_ids if vid != variant_id]
    if study.baseline_variant_id == variant_id:
        study.baseline_variant_id = None

    await db.delete(var)
    study.updated_at = utcnow()
    await db.commit()
    loaded = await load_full_study(db, study_id)
    return compute_study_analytics(loaded)


@router.put("/{study_id}/teo")
async def upsert_teo(
    study_id: int, payload: TeoUpsert, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    study = await load_full_study(db, study_id)
    if not any(v.id == payload.variant_id for v in study.variants):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Вариант для ТЭО не найден")

    existing = next((t for t in study.teo_entries if t.variant_id == payload.variant_id), None)
    if existing is None:
        existing = TeoEntry(study_id=study.id, variant_id=payload.variant_id)
        db.add(existing)

    existing.capex_purchase = payload.capex_purchase
    existing.capex_delivery = payload.capex_delivery
    existing.capex_nre = payload.capex_nre
    existing.capex_integration = payload.capex_integration
    existing.capex_training = payload.capex_training
    existing.opex_maintenance = payload.opex_maintenance
    existing.opex_consumables = payload.opex_consumables
    existing.opex_licenses = payload.opex_licenses
    existing.opex_energy = payload.opex_energy
    existing.annual_benefit = payload.annual_benefit
    existing.salvage_value = payload.salvage_value
    existing.pos_pct = payload.pos_pct
    existing.local_content_pct = payload.local_content_pct

    study.updated_at = utcnow()
    await db.commit()
    loaded = await load_full_study(db, study_id)
    return compute_study_analytics(loaded)


@router.post("/{study_id}/risks", status_code=status.HTTP_201_CREATED)
async def create_risk(
    study_id: int, payload: RiskCreate, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    study = await load_full_study(db, study_id)
    if not any(v.id == payload.variant_id for v in study.variants):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Вариант не найден")

    risk = RiskEntry(
        study_id=study.id,
        variant_id=payload.variant_id,
        description=payload.description.strip(),
        probability=payload.probability,
        impact=payload.impact,
        mitigation=payload.mitigation.strip(),
    )
    db.add(risk)
    study.updated_at = utcnow()
    await db.commit()
    loaded = await load_full_study(db, study_id)
    return compute_study_analytics(loaded)


@router.patch("/{study_id}/risks/{risk_id}")
async def update_risk(
    study_id: int, risk_id: int, payload: RiskUpdate, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    study = await load_full_study(db, study_id)
    risk = next((r for r in study.risk_entries if r.id == risk_id), None)
    if risk is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Риск не найден")

    if payload.variant_id is not None:
        if not any(v.id == payload.variant_id for v in study.variants):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Вариант не найден")
        risk.variant_id = payload.variant_id
    if payload.description is not None:
        risk.description = payload.description.strip()
    if payload.probability is not None:
        risk.probability = payload.probability
    if payload.impact is not None:
        risk.impact = payload.impact
    if payload.mitigation is not None:
        risk.mitigation = payload.mitigation.strip()

    study.updated_at = utcnow()
    await db.commit()
    loaded = await load_full_study(db, study_id)
    return compute_study_analytics(loaded)


@router.delete("/{study_id}/risks/{risk_id}")
async def delete_risk(
    study_id: int, risk_id: int, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    study = await load_full_study(db, study_id)
    risk = next((r for r in study.risk_entries if r.id == risk_id), None)
    if risk is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Риск не найден")

    await db.delete(risk)
    study.updated_at = utcnow()
    await db.commit()
    loaded = await load_full_study(db, study_id)
    return compute_study_analytics(loaded)

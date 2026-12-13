from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import AppSettings, utcnow
from app.schemas import AppSettingsOut, AppSettingsUpdate

router = APIRouter(prefix="/api/settings", tags=["settings"])


async def ensure_default_settings(db: AsyncSession) -> AppSettings:
    res = await db.execute(select(AppSettings).where(AppSettings.id == 1))
    cfg = res.scalar_one_or_none()
    if cfg is None:
        cfg = AppSettings(
            id=1,
            default_methodology="gost_kz",
            default_currency="$",
            default_exchange_rate_kzt=500.0,
            default_horizon_years=5,
            default_discount_rate_pct=14.0,
            default_cit_rate_pct=20.0,
            default_vat_rate_pct=16.0,
            default_vat_recoverable=True,
            default_niokr_tax_incentive=True,
            default_funding_source="sgd_1pct",
            default_org_name="ТОО «КазГеоАвтоматика»",
            default_approver_info="Главный инженер — тех. директор _______________",
        )
        db.add(cfg)
        await db.commit()
        await db.refresh(cfg)
    return cfg


@router.get("", response_model=AppSettingsOut)
async def get_app_settings(db: AsyncSession = Depends(get_db)) -> AppSettings:
    return await ensure_default_settings(db)


@router.put("", response_model=AppSettingsOut)
async def update_app_settings(
    payload: AppSettingsUpdate, db: AsyncSession = Depends(get_db)
) -> AppSettings:
    cfg = await ensure_default_settings(db)
    for field, val in payload.model_dump(exclude_unset=True).items():
        if val is not None:
            setattr(cfg, field, val)
    cfg.updated_at = utcnow()
    await db.commit()
    await db.refresh(cfg)
    return cfg

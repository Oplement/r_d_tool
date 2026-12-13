from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class AppSettings(Base):
    __tablename__ = "app_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    default_methodology: Mapped[str] = mapped_column(String(32), default="gost_kz", nullable=False)
    default_currency: Mapped[str] = mapped_column(String(16), default="$", nullable=False)
    default_exchange_rate_kzt: Mapped[float] = mapped_column(Float, default=500.0, nullable=False)
    default_horizon_years: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    default_discount_rate_pct: Mapped[float] = mapped_column(Float, default=14.0, nullable=False)
    default_cit_rate_pct: Mapped[float] = mapped_column(Float, default=20.0, nullable=False)
    default_vat_rate_pct: Mapped[float] = mapped_column(Float, default=16.0, nullable=False)
    default_vat_recoverable: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    default_niokr_tax_incentive: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    default_funding_source: Mapped[str] = mapped_column(String(32), default="sgd_1pct", nullable=False)
    default_org_name: Mapped[str] = mapped_column(
        String(255), default="ТОО «КазГеоАвтоматика»", nullable=False
    )
    default_approver_info: Mapped[str] = mapped_column(
        String(255), default="Технический директор _______________", nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class Study(Base):
    __tablename__ = "studies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    goal: Mapped[str] = mapped_column(Text, default="", nullable=False)
    author: Mapped[str] = mapped_column(String(150), default="", nullable=False)
    methodology: Mapped[str] = mapped_column(String(32), default="gost_kz", nullable=False)
    baseline_variant_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # GOST 7.32-2017 & Kazakhstan НИОКР attributes
    topic_code: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    udk_code: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    org_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    approver_info: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    funding_source: Mapped[str] = mapped_column(String(32), default="own", nullable=False)

    currency: Mapped[str] = mapped_column(String(16), default="$", nullable=False)
    exchange_rate_kzt: Mapped[float] = mapped_column(Float, default=500.0, nullable=False)
    horizon_years: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    discount_rate_pct: Mapped[float] = mapped_column(Float, default=14.0, nullable=False)
    cit_rate_pct: Mapped[float] = mapped_column(Float, default=20.0, nullable=False)
    vat_rate_pct: Mapped[float] = mapped_column(Float, default=16.0, nullable=False)
    vat_recoverable: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    niokr_tax_incentive: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    finalist_ids_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    columns: Mapped[list["StudyColumn"]] = relationship(
        "StudyColumn",
        back_populates="study",
        cascade="all, delete-orphan",
        order_by="StudyColumn.order_index, StudyColumn.id",
    )
    variants: Mapped[list["Variant"]] = relationship(
        "Variant",
        back_populates="study",
        cascade="all, delete-orphan",
        order_by="Variant.id",
    )
    teo_entries: Mapped[list["TeoEntry"]] = relationship(
        "TeoEntry",
        back_populates="study",
        cascade="all, delete-orphan",
    )
    risk_entries: Mapped[list["RiskEntry"]] = relationship(
        "RiskEntry",
        back_populates="study",
        cascade="all, delete-orphan",
        order_by="RiskEntry.id",
    )

    @property
    def finalist_ids(self) -> list[int]:
        try:
            raw = json.loads(self.finalist_ids_json or "[]")
            if isinstance(raw, list):
                return [int(x) for x in raw if isinstance(x, (int, float, str)) and str(x).isdigit()][:3]
        except Exception:
            pass
        return []

    @finalist_ids.setter
    def finalist_ids(self, ids: list[int]) -> None:
        cleaned: list[int] = []
        for x in ids[:3]:
            xi = int(x)
            if xi not in cleaned:
                cleaned.append(xi)
        self.finalist_ids_json = json.dumps(cleaned)


class StudyColumn(Base):
    __tablename__ = "study_columns"
    __table_args__ = (UniqueConstraint("study_id", "key", name="uq_study_column_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    study_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("studies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    order_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    key: Mapped[str] = mapped_column(String(64), nullable=False)
    label: Mapped[str] = mapped_column(String(150), nullable=False)
    data_type: Mapped[str] = mapped_column(String(16), default="number", nullable=False)
    unit: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    formula_expr: Mapped[str | None] = mapped_column(String(500), nullable=True)

    limit_op: Mapped[str | None] = mapped_column(String(16), nullable=True)
    limit_min: Mapped[float | None] = mapped_column(Float, nullable=True)
    limit_max: Mapped[float | None] = mapped_column(Float, nullable=True)
    warn_margin_pct: Mapped[float] = mapped_column(Float, default=10.0, nullable=False)

    is_scoring: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    score_direction: Mapped[str] = mapped_column(String(16), default="max", nullable=False)
    weight_pct: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)

    study: Mapped["Study"] = relationship("Study", back_populates="columns")


class Variant(Base):
    __tablename__ = "variants"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    study_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("studies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    vendor: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    trl: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_url: Mapped[str] = mapped_column(String(1000), default="", nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    values_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)

    study: Mapped["Study"] = relationship("Study", back_populates="variants")

    @property
    def values_dict(self) -> dict[str, Any]:
        try:
            data = json.loads(self.values_json or "{}")
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    @values_dict.setter
    def values_dict(self, val: dict[str, Any]) -> None:
        self.values_json = json.dumps(val or {}, ensure_ascii=False)


class TeoEntry(Base):
    __tablename__ = "teo_entries"
    __table_args__ = (UniqueConstraint("study_id", "variant_id", name="uq_teo_study_variant"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    study_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("studies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    variant_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("variants.id", ondelete="CASCADE"), nullable=False, index=True
    )

    capex_purchase: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    capex_delivery: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    capex_nre: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    capex_integration: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    capex_training: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)

    opex_maintenance: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    opex_consumables: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    opex_licenses: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    opex_energy: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)

    annual_benefit: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    salvage_value: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    pos_pct: Mapped[float] = mapped_column(Float, default=85.0, nullable=False)
    local_content_pct: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)

    study: Mapped["Study"] = relationship("Study", back_populates="teo_entries")


class RiskEntry(Base):
    __tablename__ = "risk_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    study_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("studies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    variant_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("variants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    description: Mapped[str] = mapped_column(String(500), nullable=False)
    probability: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    impact: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    mitigation: Mapped[str] = mapped_column(Text, default="", nullable=False)

    study: Mapped["Study"] = relationship("Study", back_populates="risk_entries")

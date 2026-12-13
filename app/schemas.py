from __future__ import annotations

import math
import re
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

KEY_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,62}$")
RESERVED_KEYS = {"id", "name", "vendor", "trl", "source_url", "notes", "deal_status", "reasons"}


def _clean_finite_float(v: Any) -> float | None:
    if v is None or v == "":
        return None
    val = float(v)
    if not math.isfinite(val):
        raise ValueError("Число должно быть конечным (без NaN и Infinity)")
    return val


MethodologyType = Literal["gost_kz", "incose"]
FundingSourceType = Literal["own", "sgd_1pct", "science_fund", "samruk"]


class AppSettingsOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    default_methodology: str
    default_currency: str
    default_exchange_rate_kzt: float
    default_horizon_years: int
    default_discount_rate_pct: float
    default_cit_rate_pct: float
    default_vat_rate_pct: float
    default_vat_recoverable: bool
    default_niokr_tax_incentive: bool
    default_funding_source: str
    default_org_name: str
    default_approver_info: str


class AppSettingsUpdate(BaseModel):
    default_methodology: MethodologyType | None = None
    default_currency: str | None = Field(default=None, min_length=1, max_length=16)
    default_exchange_rate_kzt: float | None = Field(default=None, gt=0.0, le=100000.0)
    default_horizon_years: int | None = Field(default=None, ge=1, le=50)
    default_discount_rate_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    default_cit_rate_pct: float | None = Field(default=None, ge=0.0, le=60.0)
    default_vat_rate_pct: float | None = Field(default=None, ge=0.0, le=50.0)
    default_vat_recoverable: bool | None = None
    default_niokr_tax_incentive: bool | None = None
    default_funding_source: FundingSourceType | None = None
    default_org_name: str | None = Field(default=None, max_length=255)
    default_approver_info: str | None = Field(default=None, max_length=255)


class StudyBase(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)
    goal: str = Field(default="", max_length=5000)
    author: str = Field(default="", max_length=150)
    methodology: MethodologyType | None = None
    baseline_variant_id: int | None = None
    topic_code: str | None = Field(default=None, max_length=120)
    udk_code: str | None = Field(default=None, max_length=120)
    org_name: str | None = Field(default=None, max_length=255)
    approver_info: str | None = Field(default=None, max_length=255)
    funding_source: FundingSourceType | None = None
    currency: str | None = Field(default=None, min_length=1, max_length=16)
    exchange_rate_kzt: float | None = Field(default=None, gt=0.0, le=100000.0)
    horizon_years: int | None = Field(default=None, ge=1, le=50)
    discount_rate_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    cit_rate_pct: float | None = Field(default=None, ge=0.0, le=60.0)
    vat_rate_pct: float | None = Field(default=None, ge=0.0, le=50.0)
    vat_recoverable: bool | None = None
    niokr_tax_incentive: bool | None = None
    finalist_ids: list[int] = Field(default_factory=list, max_length=3)


class StudyCreate(StudyBase):
    pass


class StudyUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    goal: str | None = Field(default=None, max_length=5000)
    author: str | None = Field(default=None, max_length=150)
    methodology: MethodologyType | None = None
    baseline_variant_id: int | None = None
    clear_baseline_variant: bool = False
    topic_code: str | None = Field(default=None, max_length=120)
    udk_code: str | None = Field(default=None, max_length=120)
    org_name: str | None = Field(default=None, max_length=255)
    approver_info: str | None = Field(default=None, max_length=255)
    funding_source: FundingSourceType | None = None
    currency: str | None = Field(default=None, min_length=1, max_length=16)
    exchange_rate_kzt: float | None = Field(default=None, gt=0.0, le=100000.0)
    rescale_teo_on_currency_change: bool = False
    horizon_years: int | None = Field(default=None, ge=1, le=50)
    discount_rate_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    cit_rate_pct: float | None = Field(default=None, ge=0.0, le=60.0)
    vat_rate_pct: float | None = Field(default=None, ge=0.0, le=50.0)
    vat_recoverable: bool | None = None
    niokr_tax_incentive: bool | None = None
    finalist_ids: list[int] | None = Field(default=None, max_length=3)


class StudySummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    author: str
    methodology: str
    currency: str
    exchange_rate_kzt: float
    horizon_years: int
    discount_rate_pct: float
    created_at: datetime
    updated_at: datetime


class StudyColumnInput(BaseModel):
    id: int | None = None
    order_index: int = 0
    key: str = Field(..., min_length=1, max_length=63)
    label: str = Field(..., min_length=1, max_length=150)
    data_type: Literal["number", "text", "formula"] = "number"
    unit: str = Field(default="", max_length=32)
    formula_expr: str | None = Field(default=None, max_length=500)

    limit_op: Literal["none", "<=", ">=", "between"] | None = "none"
    limit_min: float | None = None
    limit_max: float | None = None
    warn_margin_pct: float = Field(default=10.0, ge=0.0, le=100.0)

    is_scoring: bool = False
    score_direction: Literal["max", "min"] = "max"
    weight_pct: float = Field(default=0.0, ge=0.0, le=1000.0)

    @field_validator("key")
    @classmethod
    def validate_key(cls, v: str) -> str:
        v = v.strip()
        if not KEY_RE.match(v):
            raise ValueError(
                f"Ключ '{v}' должен содержать только латинские буквы, цифры и '_' и не начинаться с цифры"
            )
        if v.lower() in RESERVED_KEYS:
            raise ValueError(f"Ключ '{v}' зарезервирован системой")
        return v

    @field_validator("limit_min", "limit_max", mode="before")
    @classmethod
    def validate_limits(cls, v: Any) -> float | None:
        return _clean_finite_float(v)

    @model_validator(mode="after")
    def check_column_consistency(self) -> "StudyColumnInput":
        op = self.limit_op or "none"
        if self.data_type == "text":
            self.limit_op = "none"
            self.limit_min = None
            self.limit_max = None
            self.is_scoring = False
            self.weight_pct = 0.0
            self.formula_expr = None
        else:
            if op == "<=":
                if self.limit_max is None and self.limit_min is not None:
                    self.limit_max = self.limit_min
                    self.limit_min = None
                if self.limit_max is None:
                    raise ValueError(f"Для ограничения '<=' в столбце '{self.label}' укажите верхний порог")
            elif op == ">=":
                if self.limit_min is None and self.limit_max is not None:
                    self.limit_min = self.limit_max
                    self.limit_max = None
                if self.limit_min is None:
                    raise ValueError(f"Для ограничения '>=' в столбце '{self.label}' укажите нижний порог")
            elif op == "between":
                if self.limit_min is None or self.limit_max is None:
                    raise ValueError(
                        f"Для ограничения 'between' в столбце '{self.label}' укажите минимум и максимум"
                    )
                if self.limit_min > self.limit_max:
                    raise ValueError(
                        f"В столбце '{self.label}' минимум ({self.limit_min}) не может быть больше максимума ({self.limit_max})"
                    )
            else:
                self.limit_op = "none"
                self.limit_min = None
                self.limit_max = None

        if self.data_type == "formula":
            if not self.formula_expr or not self.formula_expr.strip():
                raise ValueError(f"Для вычисляемого столбца '{self.label}' необходимо задать формулу")
        else:
            self.formula_expr = None
        return self


class StudyColumnOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    study_id: int
    order_index: int
    key: str
    label: str
    data_type: str
    unit: str
    formula_expr: str | None
    limit_op: str | None
    limit_min: float | None
    limit_max: float | None
    warn_margin_pct: float
    is_scoring: bool
    score_direction: str
    weight_pct: float
    dependencies: list[str] = Field(default_factory=list)


class ColumnsBatchUpdate(BaseModel):
    columns: list[StudyColumnInput]


class VariantCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    vendor: str = Field(default="", max_length=255)
    trl: int | None = Field(default=None, ge=1, le=9)
    source_url: str = Field(default="", max_length=1000)
    notes: str = Field(default="", max_length=5000)
    values: dict[str, Any] = Field(default_factory=dict)


class VariantUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    vendor: str | None = Field(default=None, max_length=255)
    trl: int | None = Field(default=None, ge=1, le=9)
    clear_trl: bool = False
    source_url: str | None = Field(default=None, max_length=1000)
    notes: str | None = Field(default=None, max_length=5000)
    values: dict[str, Any] | None = None


class TeoUpsert(BaseModel):
    variant_id: int
    capex_purchase: float = Field(default=0.0, ge=0.0)
    capex_delivery: float = Field(default=0.0, ge=0.0)
    capex_nre: float = Field(default=0.0, ge=0.0)
    capex_integration: float = Field(default=0.0, ge=0.0)
    capex_training: float = Field(default=0.0, ge=0.0)
    opex_maintenance: float = Field(default=0.0, ge=0.0)
    opex_consumables: float = Field(default=0.0, ge=0.0)
    opex_licenses: float = Field(default=0.0, ge=0.0)
    opex_energy: float = Field(default=0.0, ge=0.0)
    annual_benefit: float = Field(default=0.0, ge=0.0)
    salvage_value: float = Field(default=0.0)
    pos_pct: float = Field(default=85.0, ge=1.0, le=100.0)
    local_content_pct: float = Field(default=0.0, ge=0.0, le=100.0)

    @field_validator(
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
        "pos_pct",
        "local_content_pct",
    )
    @classmethod
    def check_finite(cls, v: float) -> float:
        if not math.isfinite(v):
            raise ValueError("Финансовый показатель должен быть конечным числом")
        return float(v)


class RiskCreate(BaseModel):
    variant_id: int
    description: str = Field(..., min_length=1, max_length=500)
    probability: int = Field(default=3, ge=1, le=5)
    impact: int = Field(default=3, ge=1, le=5)
    mitigation: str = Field(default="", max_length=2000)


class RiskUpdate(BaseModel):
    variant_id: int | None = None
    description: str | None = Field(default=None, min_length=1, max_length=500)
    probability: int | None = Field(default=None, ge=1, le=5)
    impact: int | None = Field(default=None, ge=1, le=5)
    mitigation: str | None = Field(default=None, max_length=2000)


class ExportRequest(BaseModel):
    scope: Literal["variants", "full"] = "full"
    format: Literal["xlsx", "pdf"] = "xlsx"
    selected_keys: list[str] | None = None
    include_system_columns: list[str] | None = None
    auto_include_dependencies: bool = True
    pdf_orientation: Literal["auto", "portrait", "landscape"] = "auto"

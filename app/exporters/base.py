from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote


@dataclass
class ExportOptions:
    scope: str = "full"  # "variants" | "full"
    selected_keys: list[str] | None = None
    include_system_columns: list[str] | None = None
    auto_include_dependencies: bool = True
    pdf_orientation: str = "auto"  # "auto" | "portrait" | "landscape"


@dataclass
class ExportArtifact:
    content: bytes
    media_type: str
    filename_ascii: str
    filename_utf8: str


class BaseExporter(ABC):
    """Abstract base class for all report exporters (.xlsx, .pdf, future .docx)."""

    extension: str
    media_type: str

    @abstractmethod
    def export(self, analytics: dict[str, Any], options: ExportOptions) -> ExportArtifact:
        """Generates binary document bytes and validates integrity before returning."""


def build_safe_filenames(study_title: str, suffix: str, ext: str) -> tuple[str, str]:
    clean_utf8 = re.sub(r'[\\/*?:"<>|\r\n\t]+', "_", study_title).strip(" ._")
    if not clean_utf8:
        clean_utf8 = "RD_Report"
    clean_utf8 = clean_utf8[:80]
    utf8_name = f"{clean_utf8}_{suffix}.{ext}"
    ascii_slug = re.sub(r"[^A-Za-z0-9_-]+", "_", clean_utf8).strip("_")
    if not ascii_slug:
        ascii_slug = "rd_study"
    ascii_suffix = re.sub(r"[^A-Za-z0-9_-]+", "_", suffix).strip("_")
    if not ascii_suffix:
        ascii_suffix = "report"
    ascii_name = f"{ascii_slug}_{ascii_suffix}.{ext}"
    return ascii_name, utf8_name


def build_content_disposition(ascii_filename: str, utf8_filename: str) -> str:
    """RFC 5987 compliant Content-Disposition header for Cyrillic filenames."""
    encoded = quote(utf8_filename, safe="")
    return f"attachment; filename=\"{ascii_filename}\"; filename*=UTF-8''{encoded}"


def resolve_export_columns(
    all_columns: list[dict[str, Any]],
    selected_keys: list[str] | None,
    auto_include_dependencies: bool,
) -> tuple[list[dict[str, Any]], set[str]]:
    """
    Returns (ordered_exported_columns, missing_dependency_formula_keys).
    If `auto_include_dependencies` is True, automatically pulls in any referenced study columns.
    If False, marks formula columns whose dependencies were deselected so the exporter
    writes static cached numeric values + cell comment instead of broken #REF!.
    """
    if selected_keys is None:
        selected_set = {c["key"] for c in all_columns}
    else:
        selected_set = set(selected_keys)

    if auto_include_dependencies:
        changed = True
        while changed:
            changed = False
            for col in all_columns:
                if col["key"] in selected_set and col["data_type"] == "formula":
                    for dep in col.get("all_dependencies", []):
                        if dep != "trl" and dep not in selected_set:
                            selected_set.add(dep)
                            changed = True

    exported = [c for c in all_columns if c["key"] in selected_set]
    exported_keys = {c["key"] for c in exported}

    fallback_formula_keys: set[str] = set()
    for col in exported:
        if col["data_type"] == "formula":
            for dep in col.get("dependencies", []):
                if dep != "trl" and dep not in exported_keys:
                    fallback_formula_keys.add(col["key"])
                    break

    return exported, fallback_formula_keys

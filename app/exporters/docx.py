from __future__ import annotations

from typing import Any

from app.exporters.base import BaseExporter, ExportArtifact, ExportOptions


class DocxExporter(BaseExporter):
    """
    Architectural placeholder for future Word (.docx) export via docxtpl.
    Preserves unified BaseExporter interface without modifying core analytics.
    """

    extension = "docx"
    media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

    def export(self, analytics: dict[str, Any], options: ExportOptions) -> ExportArtifact:
        raise NotImplementedError("Экспорт в Word (.docx) зарезервирован для следующей версии.")

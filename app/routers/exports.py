from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.engine.analytics import compute_study_analytics
from app.exporters.base import ExportOptions, build_content_disposition
from app.routers.studies import load_full_study
from app.schemas import ExportRequest

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/studies", tags=["exports"])


@router.post("/{study_id}/export")
async def export_study_report(
    study_id: int,
    payload: ExportRequest,
    db: AsyncSession = Depends(get_db),
) -> Response:
    study = await load_full_study(db, study_id)
    analytics = compute_study_analytics(study)

    opts = ExportOptions(
        scope=payload.scope,
        selected_keys=payload.selected_keys,
        include_system_columns=payload.include_system_columns,
        auto_include_dependencies=payload.auto_include_dependencies,
        pdf_orientation=payload.pdf_orientation,
    )

    try:
        if payload.format == "xlsx":
            from app.exporters.excel import ExcelExporter

            exporter = ExcelExporter()
        elif payload.format == "pdf":
            from app.exporters.pdf import PdfExporter

            exporter = PdfExporter()
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Неподдерживаемый формат выгрузки: {payload.format}",
            )

        artifact = exporter.export(analytics, opts)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Export failed for study_id=%s format=%s", study_id, payload.format)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Ошибка формирования документа ({payload.format.upper()}): {exc}",
        ) from exc

    headers = {
        "Content-Disposition": build_content_disposition(
            artifact.filename_ascii, artifact.filename_utf8
        ),
        "Cache-Control": "no-store",
    }
    return Response(content=artifact.content, media_type=artifact.media_type, headers=headers)

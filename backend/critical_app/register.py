"""Official-ID and text search and filtered Excel export for the local register."""

from io import BytesIO
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
from openpyxl import Workbook
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from critical_app.database import database_engine
from critical_app.gte_deadlines import gte_deadline_conflicts
from critical_app.readiness import schema_ready

router = APIRouter(prefix="/tenders")
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class ExportInput(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=10_000)


def safe_spreadsheet_text(value):
    if isinstance(value, str) and (value[:1] in ("\t", "\r") or value.lstrip()[:1] in ("=", "+", "-", "@")):
        return "'" + value
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


@router.post("/export", response_class=Response)
def export_tenders(selection: ExportInput):
    ids = list(dict.fromkeys(selection.ids))
    try:
        with database_engine().connect() as connection:
            with connection.begin():
                connection.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                if not schema_ready(connection):
                    raise HTTPException(503, "Database migrations are incomplete. Run local setup.")
                rows = connection.execute(text("""
                    SELECT t.title, coalesce(t.verified_reference,t.official_id), s.name, t.buyer, t.consignee,
                        (SELECT string_agg(r.label, ', ' ORDER BY r.sort_order)
                         FROM current_tender_regions tr JOIN regions r ON r.key=tr.region_key WHERE tr.tender_id=t.id),
                        (SELECT string_agg(c.label, ', ' ORDER BY c.sort_order) FROM categories c
                         WHERE EXISTS(SELECT 1 FROM tender_items i WHERE
                             i.tender_id=t.id AND i.category_key=c.key AND (i.classification='confirmed'
                             OR (t.review_state='review' AND i.classification='review')))),
                        t.published, t.deadline_date, t.deadline, t.procurement_status, t.review_state,t.url,
                        (SELECT e.value FROM verification_evidence e WHERE e.tender_id=t.id AND e.field='gte_listed_end'
                            ORDER BY e.observed_at DESC,e.id DESC LIMIT 1)
                    FROM unnest(CAST(:ids AS uuid[])) WITH ORDINALITY AS chosen(id, ord)
                    JOIN tenders t ON t.id=chosen.id JOIN sources s ON s.key=t.source_key
                    ORDER BY chosen.ord
                """), {"ids": ids}).all()
    except HTTPException:
        raise
    except (ValueError, SQLAlchemyError):
        raise HTTPException(503, "The local register could not be exported.") from None
    if not rows:
        raise HTTPException(404, "The selected tenders are no longer in the register.")
    book = Workbook(write_only=True)
    sheet = book.create_sheet(title="Tenders")
    sheet.append(("Title or listing label", "Tender ID / listing reference", "Source", "Buyer", "Consignee",
                  "Delivery region", "Equipment", "Published", "Deadline date", "Deadline with time",
                  "Procurement status", "Review status", "Official notice URL", "GTE listing closing time",
                  "Document closing time under review"))
    for row in rows:
        values = list(row)
        conflict = gte_deadline_conflicts(values[13], values[9], values[8])
        document_close = (values[9] or values[8]) if conflict else None
        if conflict:
            values[8] = values[9] = None
        sheet.append([safe_spreadsheet_text(value) for value in (*values, document_close)])
    stream = BytesIO()
    book.save(stream)
    return Response(stream.getvalue(), media_type=XLSX_TYPE, headers={
        "Content-Disposition": 'attachment; filename="criticalcare-tenders.xlsx"', "Cache-Control": "no-store",
    })

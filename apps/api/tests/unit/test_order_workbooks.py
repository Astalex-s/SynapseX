from io import BytesIO
from zipfile import ZipFile

import pytest
from openpyxl import Workbook

from synapsex.modules.crm.order_workbooks import (
    HEADERS,
    MAX_XML_BYTES,
    SHEET,
    WorkbookError,
    export_workbook,
    parse_workbook,
)
from synapsex.modules.crm.orders import OrderInput


def test_export_roundtrip_keeps_money_long_text_and_formula_like_titles() -> None:
    source = OrderInput.model_validate(
        {
            "title": "=1+1",
            "platform": "Kwork",
            "description": "т" * 50_000,
            "quoted_amount": "1200.035",
            "source_at": "2026-12-05T15:00:00+05:00",
        }
    )
    workbook = export_workbook([source])
    parsed = parse_workbook(workbook)
    assert parsed.preview.valid_count == 1
    assert parsed.records[0][1] == source
    assert parse_workbook(workbook).records == parsed.records
    assert parse_workbook(export_workbook([])).records == []


def test_preview_reports_formula_and_invalid_data_with_row_numbers() -> None:
    workbook = Workbook()
    sheet = workbook.create_sheet(SHEET)
    sheet.append(HEADERS)
    sheet.append(["=1+1", "Kwork"])
    sheet.append(["Название без площадки"])
    sheet.append(["Название с площадкой", "Kwork"])
    stream = BytesIO()
    workbook.save(stream)
    preview = parse_workbook(stream.getvalue()).preview
    assert preview.valid_count == 1
    assert [(row.row, bool(row.errors)) for row in preview.rows] == [
        (2, True),
        (3, True),
        (4, False),
    ]


@pytest.mark.parametrize("filename", ["xl/vbaProject.bin", "xl/externalLinks/externalLink1.xml"])
def test_rejects_active_workbook_parts(filename: str) -> None:
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr(filename, "fixture")
    with pytest.raises(WorkbookError, match="Макросы"):
        parse_workbook(stream.getvalue())


def test_rejects_archive_above_decompression_budget() -> None:
    from zipfile import ZIP_DEFLATED

    stream = BytesIO()
    with ZipFile(stream, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("xl/sharedStrings.xml", " " * (MAX_XML_BYTES + 1))
    with pytest.raises(WorkbookError, match="Слишком большой"):
        parse_workbook(stream.getvalue())

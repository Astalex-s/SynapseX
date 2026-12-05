from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from io import BytesIO
from uuid import NAMESPACE_URL, UUID, uuid5
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.utils.exceptions import IllegalCharacterError, InvalidFileException
from pydantic import BaseModel, ValidationError

from .orders import OrderInput

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
# These bounds keep parsing predictable in a single API worker and fit the proxy upload limit.
MAX_FILE_BYTES = 1_000_000
MAX_XML_BYTES = 12_000_000
MAX_ARCHIVE_PARTS = 100
MAX_ROWS = 500
TEXT_PART = 32_000
SHEET = "Заказы"
FIELDS = tuple(OrderInput.model_fields)
HEADERS = (*FIELDS, "description_continued")
AMOUNTS = {"quoted_amount", "commission", "tax"}


class WorkbookError(ValueError):
    pass


class PreviewRow(BaseModel):
    row: int
    title: str | None = None
    platform: str | None = None
    errors: list[str]


class OrderImportPreview(BaseModel):
    fingerprint: str
    rows: list[PreviewRow]
    valid_count: int


class OrderImportResult(BaseModel):
    created: int
    skipped: int


@dataclass
class ParsedOrders:
    preview: OrderImportPreview
    records: list[tuple[UUID, OrderInput]]


def export_workbook(rows: Sequence[OrderInput]) -> bytes:
    book = Workbook(write_only=True)
    sheet = book.create_sheet(SHEET)
    sheet.append(HEADERS)
    for order in rows:
        # Decimal values and UTC offsets stay exact as text. User text must never become formulas.
        data = order.model_dump(mode="json", include=set(FIELDS))
        tail = order.description[TEXT_PART:]
        data["description"] = order.description[:TEXT_PART]
        try:
            cells = []
            for value in [*(data[name] for name in FIELDS), tail]:
                cell = WriteOnlyCell(sheet, value=value)
                if isinstance(value, str):
                    cell.data_type = "s"
                cells.append(cell)
            sheet.append(cells)
        except IllegalCharacterError as error:
            raise WorkbookError("Заказ содержит символ, который Excel не поддерживает") from error
    target = BytesIO()
    book.save(target)
    workbook_data = target.getvalue()
    # An exported workbook should also fit the limits used by its importer.
    if len(workbook_data) > MAX_FILE_BYTES:
        raise WorkbookError("Уточните фильтры. Размер выгрузки ограничен 1 МБ")
    try:
        validate_archive(workbook_data)
    except WorkbookError as error:
        raise WorkbookError("Уточните фильтры. Данные не помещаются в одну книгу XLSX") from error
    return workbook_data


def validate_archive(data: bytes) -> None:
    with ZipFile(BytesIO(data)) as archive:
        parts = archive.infolist()
        names = {part.filename for part in parts}
        if (
            len(parts) != len(names)
            or len(parts) > MAX_ARCHIVE_PARTS
            or sum(part.file_size for part in parts) > MAX_XML_BYTES
        ):
            raise WorkbookError("Слишком большой или повреждённый архив XLSX")
        if any(
            part.flag_bits & 1
            or name.startswith("/")
            or ".." in name.split("/")
            or "vbaproject" in name.lower()
            or name.startswith(("xl/externalLinks/", "xl/embeddings/"))
            for part in parts
            for name in (part.filename,)
        ):
            raise WorkbookError("Макросы, вложения и внешние книги в XLSX не поддерживаются")


def read_fields(values: dict[str, object]) -> OrderInput:
    fields = {name: value for name, value in values.items() if value is not None}
    tail = fields.pop("description_continued", "")
    if not isinstance(tail, str) or not isinstance(fields.get("description", ""), str):
        raise WorkbookError("description: ожидается текст")
    if tail:
        fields["description"] = f"{fields.get('description', '')}{tail}"
    for name in AMOUNTS:
        value = fields.get(name)
        if isinstance(value, (str, int, float)) and not isinstance(value, bool):
            fields[name] = str(value).strip().replace(",", ".")
    source = fields.get("source_at")
    if source is not None and not (
        (isinstance(source, str) and "T" in source)
        or (isinstance(source, datetime) and source.utcoffset() is not None)
    ):
        raise WorkbookError("source_at: укажите текстовую дату ISO 8601 с часовым смещением")
    return OrderInput.model_validate(fields)


def parse_workbook(data: bytes) -> ParsedOrders:
    digest = sha256(data).hexdigest()
    if not data or len(data) > MAX_FILE_BYTES:
        raise WorkbookError("Выберите XLSX размером до 1 МБ")
    try:
        validate_archive(data)
        book = load_workbook(BytesIO(data), read_only=True, keep_links=False, data_only=False)
        try:
            if SHEET not in book.sheetnames:
                raise WorkbookError(
                    "В книге отсутствует лист «Заказы». Используйте шаблон SynapseX"
                )
            return read_orders_sheet(book, digest)
        finally:
            book.close()
    except WorkbookError:
        raise
    except (
        BadZipFile,
        InvalidFileException,
        ParseError,
        KeyError,
        ValueError,
        TypeError,
        IndexError,
        UnicodeError,
    ) as error:
        raise WorkbookError(
            "Не удалось прочитать XLSX. Сохраните книгу заново по шаблону"
        ) from error


def read_orders_sheet(book: Workbook, digest: str) -> ParsedOrders:
    sheet = book[SHEET]
    if sheet.max_row is not None and sheet.max_row > MAX_ROWS + 1:
        raise WorkbookError(f"В книге должно быть не больше {MAX_ROWS} строк заказов")
    if sheet.max_column is not None and sheet.max_column > len(HEADERS):
        raise WorkbookError("В шаблоне есть лишние столбцы")
    # Read actual cells even if the workbook understates its dimensions.
    sheet.reset_dimensions()
    rows = sheet.iter_rows(max_col=len(HEADERS) + 1)
    header = next(rows, ())
    names = [cell.value for cell in header]
    if tuple(names[: len(HEADERS)]) != HEADERS or any(names[len(HEADERS) :]):
        raise WorkbookError("Столбцы книги должны совпадать с шаблоном SynapseX")
    previews = []
    records = []
    for number, row in enumerate(rows, 2):
        if number > MAX_ROWS + 1:
            raise WorkbookError(f"В книге должно быть не больше {MAX_ROWS} строк заказов")
        if all(cell.value is None for cell in row):
            continue
        if any(cell.data_type == "f" for cell in row):
            previews.append(
                PreviewRow(row=number, errors=["Формулы в импортируемых строках запрещены"])
            )
            continue
        if row[-1].value is not None:
            previews.append(PreviewRow(row=number, errors=["В строке заполнены лишние столбцы"]))
            continue
        try:
            order = read_fields(dict(zip(HEADERS, (cell.value for cell in row[:-1]), strict=True)))
        except ValidationError as error:
            fields = ", ".join(
                sorted({str(item["loc"][0]) for item in error.errors() if item["loc"]})
            )
            previews.append(PreviewRow(row=number, errors=[f"Проверьте поля: {fields}"]))
        except WorkbookError as error:
            previews.append(PreviewRow(row=number, errors=[str(error)]))
        else:
            previews.append(
                PreviewRow(row=number, title=order.title, platform=order.platform, errors=[])
            )
            # The same immutable snapshot and row number always point to the same order.
            records.append((uuid5(NAMESPACE_URL, f"synapsex:orders:{digest}:{number}"), order))
    return ParsedOrders(
        OrderImportPreview(fingerprint=digest, rows=previews, valid_count=len(records)), records
    )

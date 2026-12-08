import re
from io import BytesIO
from pathlib import PurePath
from zipfile import BadZipFile, ZipFile

MAX_FILE_BYTES = 25 * 1024 * 1024
MAX_DOCX_EXPANDED_BYTES = 100 * 1024 * 1024
MAX_DOCX_ENTRIES = 2_000
TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}
ACTIVE_MARKUP = re.compile(
    r"<\s*(?:!doctype\s+html|\?xml|/?(?:html|script|iframe|svg|object|embed)\b)", re.I
)


class InvalidFile(ValueError):
    pass


def safe_filename(name: str) -> str:
    if (
        not name
        or len(name.encode("utf-8")) > 240
        or name != name.strip()
        or name in {".", ".."}
        or any(char in '/\\:<>"|?*' or ord(char) < 32 for char in name)
    ):
        raise InvalidFile("Недопустимое имя файла")
    return name


def inspect_docx(data: bytes) -> bool:
    # Check the package directory without extracting attacker-controlled filenames to disk.
    try:
        with ZipFile(BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_DOCX_ENTRIES:
                return False
            names = {entry.filename for entry in entries}
            return (
                len(names) == len(entries)
                and {"[Content_Types].xml", "word/document.xml"} <= names
                and sum(entry.file_size for entry in entries) <= MAX_DOCX_EXPANDED_BYTES
                and all(
                    not entry.flag_bits & 1
                    and not entry.filename.startswith("/")
                    and "\\" not in entry.filename
                    and ":" not in entry.filename
                    and ".." not in entry.filename.split("/")
                    and "vbaproject" not in entry.filename.lower()
                    and not entry.filename.lower().startswith(("word/embeddings/", "word/activex/"))
                    for entry in entries
                )
            )
    except BadZipFile:
        return False


def inspect_file(name: str, data: bytes) -> str:
    extension = PurePath(safe_filename(name)).suffix.lower()
    if extension not in TYPES:
        raise InvalidFile("Формат файла не поддерживается")
    if not 0 < len(data) <= MAX_FILE_BYTES:
        raise InvalidFile("Размер файла должен быть от 1 байта до 25 МБ")

    match extension:
        case ".pdf":
            valid = data.startswith(b"%PDF-") and data.rstrip().endswith(b"%%EOF")
        case ".docx":
            valid = inspect_docx(data)
        case ".png":
            valid = data.startswith(b"\x89PNG\r\n\x1a\n") and data[12:16] == b"IHDR"
        case ".jpg" | ".jpeg":
            valid = data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9")
        case ".webp":
            valid = (
                data.startswith(b"RIFF")
                and data[8:12] == b"WEBP"
                and int.from_bytes(data[4:8], "little") == len(data) - 8
            )
        case _:
            try:
                body = data.decode("utf-8-sig")
            except UnicodeDecodeError as error:
                raise InvalidFile("Текстовый файл должен быть в UTF-8") from error
            valid = not ACTIVE_MARKUP.search(body) and not any(
                ord(char) < 32 and char not in "\t\r\n" for char in body
            )
    if not valid:
        raise InvalidFile("Содержимое файла не соответствует допустимому формату")
    return TYPES[extension]

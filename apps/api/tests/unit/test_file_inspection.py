from io import BytesIO
from zipfile import ZipFile

import pytest

from synapsex.modules.files.inspection import MAX_FILE_BYTES, InvalidFile, inspect_file


def test_rejects_traversal_active_markup_oversize_and_mismatched_formats() -> None:
    for name, body in (
        ("../doc.txt", b"test"),
        ("doc.md", b"<svg>active</svg>"),
        ("doc.txt", b"x" * (MAX_FILE_BYTES + 1)),
        ("image.png", b"not an image"),
        ("doc.txt", b"\x00"),
    ):
        with pytest.raises(InvalidFile):
            inspect_file(name, body)
    assert inspect_file("plan.txt", "План".encode()) == "text/plain"


def test_rejects_docx_with_traversal_entries() -> None:
    document = BytesIO()
    with ZipFile(document, "w") as archive:
        archive.writestr("[Content_Types].xml", "")
        archive.writestr("word/document.xml", "")
        archive.writestr("../bad.txt", "")
    with pytest.raises(InvalidFile):
        inspect_file("plan.docx", document.getvalue())

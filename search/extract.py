"""Turn an uploaded file into plain text."""
import io

from pypdf import PdfReader
from pypdf.errors import PyPdfError

TEXT_TYPES = (".txt", ".md")
SUPPORTED_TYPES = TEXT_TYPES + (".pdf",)


class UnreadableFile(Exception):
    """The file could not be turned into text. The message is safe to show."""


def extract_text(name: str, data: bytes) -> str:
    lower = name.lower()
    if lower.endswith(TEXT_TYPES):
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            raise UnreadableFile("This text file is not UTF-8.") from None
    if lower.endswith(".pdf"):
        try:
            reader = PdfReader(io.BytesIO(data))
            pages = [page.extract_text() or "" for page in reader.pages]
        except (PyPdfError, ValueError, KeyError):
            raise UnreadableFile("This PDF could not be read.") from None
        return "\n\n".join(pages)
    raise UnreadableFile("Supported files: " + ", ".join(SUPPORTED_TYPES))

from pypdf import PdfReader
from pypdf.errors import PyPdfError
from rest_framework.exceptions import ValidationError

MAX_CHARS = 60_000
MAX_PAGES = 60


def extract_text(upload):
    """Plain text of a PDF, .txt or .md file. The agent only ever sees this text."""
    name = upload.name.lower()
    if name.endswith(".pdf"):
        try:
            pages = PdfReader(upload).pages[:MAX_PAGES]
            text = "\n".join(page.extract_text() or "" for page in pages)
        except (PyPdfError, ValueError, KeyError, RecursionError) as exc:
            raise ValidationError("This PDF can't be read.") from exc
    elif name.endswith((".txt", ".md")):
        text = upload.read().decode("utf-8", errors="replace")
    else:
        raise ValidationError("Use a PDF, .txt or .md file.")
    return text.replace("\x00", "").strip()[:MAX_CHARS]

"""Gets the text out of a PDF."""

import re
from contextlib import closing

from backend.errors import DocumentTooLarge, InvalidDocument

# A page with less text than this is a picture, perhaps with the name of a scanner app on it.
MIN_LETTERS_PER_PAGE = 40

# "every-\nthing" is one word that was split at the end of a line.
_SPLIT_WORD = re.compile(r"(?<=\w)[-\u00ad\u2010\ufffe\x02]\s*\n\s*(?=[a-z])")
_NOT_TEXT = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


def read_pages(data: bytes, max_pages: int) -> list[str]:
    """The text of each page. Run this in a worker thread: a long PDF takes a few seconds."""
    import pypdfium2  # Here, because it is only needed once you add a document.
    from pypdfium2.raw import FPDF_ERR_PASSWORD

    try:
        document = pypdfium2.PdfDocument(data)
    except pypdfium2.PdfiumError as error:
        if error.err_code == FPDF_ERR_PASSWORD:
            raise InvalidDocument(
                "This PDF is locked with a password.",
                "Open it in your PDF reader, print it to a new PDF, and add that one.",
            ) from error
        raise InvalidDocument(
            "This file is damaged, or it is not a PDF.", "Check that it opens in your PDF reader."
        ) from error

    with closing(document):
        if len(document) > max_pages:
            raise DocumentTooLarge(
                f"This PDF has {len(document)} pages. The limit is {max_pages}.",
                "Split it, or raise JARVIS_MAX_DOCUMENT_PAGES.",
            )
        pages = []
        for number in range(len(document)):
            try:
                with closing(document[number]) as page, closing(page.get_textpage()) as text:
                    pages.append(clean(text.get_text_bounded()))
            except pypdfium2.PdfiumError:
                pages.append("")  # One broken page is no reason to refuse the others.

    if sum(map(len, pages)) < MIN_LETTERS_PER_PAGE * len(pages):
        raise InvalidDocument(
            "There is almost no text in this PDF. It is probably a scan: a photo of each page.",
            "JARVIS cannot read pictures. A program with text recognition (OCR) can add the text.",
        )
    return pages


def clean(text: str) -> str:
    text = _SPLIT_WORD.sub("", text)
    return " ".join(_NOT_TEXT.sub(" ", text).split())

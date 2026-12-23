"""Makes small PDF files, so that the tests need no example files from elsewhere."""

import base64
import textwrap

# One page with "The secret garden opens at nine.", locked with a password by the pypdf library.
LOCKED = (
    "JVBERi0xLjMKJeLjz9MKMSAwIG9iago8PAovVHlwZSAvQ2F0YWxvZwovUGFnZXMgMiAwIFIKPj4KZW5kb2JqCjIg"
    "MCBvYmoKPDwKL1R5cGUgL1BhZ2VzCi9Db3VudCAxCi9LaWRzIFsgMyAwIFIgXQo+PgplbmRvYmoKMyAwIG9iago8"
    "PAovVHlwZSAvUGFnZQovUGFyZW50IDIgMCBSCi9NZWRpYUJveCBbIDAgMCA1OTUgODQyIF0KL1Jlc291cmNlcyA8"
    "PAovRm9udCA8PAovRjEgNCAwIFIKPj4KPj4KL0NvbnRlbnRzIDUgMCBSCj4+CmVuZG9iago0IDAgb2JqCjw8Ci9U"
    "eXBlIC9Gb250Ci9TdWJ0eXBlIC9UeXBlMQovQmFzZUZvbnQgL0hlbHZldGljYQo+PgplbmRvYmoKNSAwIG9iago8"
    "PAovTGVuZ3RoIDcxCj4+CnN0cmVhbQqo7R0tArTu3cIiI6bL2ISDrn2u3NILT/ms2BSG9AGebxRUBjEJWItAp6ph"
    "s8ii4A9CGncJFHXclO6orhkf9wEycVJMvsB1zAplbmRzdHJlYW0KZW5kb2JqCjYgMCBvYmoKPDwKL1YgMgovUiAz"
    "Ci9MZW5ndGggMTI4Ci9QIDQyOTQ5NjcyOTIKL0ZpbHRlciAvU3RhbmRhcmQKL08gPDk2MmNkMzYwOWVhYTEyNGY0"
    "MzhlNTRiMTE2MTQ1ZGUxMTU2ZTE1NjViMjQ0MjMyMTk4ZDk0MzEzZDQ4YTExY2U+Ci9VIDxhMzE4ZGU5MzczM2Ix"
    "MmE5OGRjY2M4MTA2NWM2ZDIyOTI4YmY0ZTVlNGU3NThhNDE2NDAwNGU1NmZmZmEwMTA4Pgo+PgplbmRvYmoKeHJl"
    "ZgowIDcKMDAwMDAwMDAwMCA2NTUzNSBmIAowMDAwMDAwMDE1IDAwMDAwIG4gCjAwMDAwMDAwNjQgMDAwMDAgbiAK"
    "MDAwMDAwMDEyMyAwMDAwMCBuIAowMDAwMDAwMjUxIDAwMDAwIG4gCjAwMDAwMDAzMjEgMDAwMDAgbiAKMDAwMDAw"
    "MDQ0MiAwMDAwMCBuIAp0cmFpbGVyCjw8Ci9TaXplIDcKL1Jvb3QgMSAwIFIKL0lEIFsgPDZjOTg4NTYxNjk4NTk0"
    "MTQ4YzJiZjYzNTUyMzJiYmQyPiA8NmM5ODg1NjE2OTg1OTQxNDhjMmJmNjM1NTIzMmJiZDI+IF0KL0VuY3J5cHQg"
    "NiAwIFIKPj4Kc3RhcnR4cmVmCjY1NwolJUVPRgo="
)


def make_pdf(*pages: str) -> bytes:
    """A real PDF with one page for each text. An empty text gives a page without any words."""
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", "", "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for text in pages:
        lines = " ".join(f"({_escape(line)}) Tj T*" for line in textwrap.wrap(text, 90))
        content = f"BT /F1 9 Tf 11 TL 40 800 Td {lines} ET"
        objects.append(f"<< /Length {len(content)} >>\nstream\n{content}\nendstream")
        objects.append(
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {len(objects)} 0 R >>"
        )
        kids.append(f"{len(objects)} 0 R")
    objects[1] = f"<< /Type /Pages /Count {len(kids)} /Kids [{' '.join(kids)}] >>"

    data = b"%PDF-1.4\n"
    places = []
    for number, content in enumerate(objects, start=1):
        places.append(len(data))
        data += f"{number} 0 obj\n{content}\nendobj\n".encode("latin-1")
    table = "".join(f"{place:010} 00000 n \n" for place in places)
    end = f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n{table}"
    end += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{len(data)}\n%%EOF"
    return data + end.encode()


def locked_pdf() -> bytes:
    return base64.b64decode(LOCKED)


def _escape(line: str) -> str:
    return line.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")

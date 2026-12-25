"""Checks for text and numbers that come from outside. Used by every request that takes them."""

import re
from typing import Annotated

from annotated_types import Ge, Le
from pydantic import AfterValidator, StringConstraints

# Characters without a picture, except tab and new line. No keyboard types them, and some
# programs stop reading at the first one.
_CONTROLS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")


def clean(text: str) -> str:
    """Text that can be saved, sent and shown everywhere.

    A program can cut an emoji in half, and half an emoji cannot be saved. It becomes "�".
    """
    whole = text.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
    return _CONTROLS.sub("", whole)


CleanText = Annotated[str, AfterValidator(clean)]
# First cleaned and trimmed, then measured: spaces alone are not a message.
SomeText = Annotated[CleanText, AfterValidator(str.strip), StringConstraints(min_length=1)]
# The numbers that the database gives to its rows. It cannot even look for a larger one.
RowId = Annotated[int, Ge(1), Le(2**63 - 1)]
ConversationId = Annotated[str, StringConstraints(max_length=64)]

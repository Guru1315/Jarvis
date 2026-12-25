"""Add, list and delete PDF documents."""

from typing import Annotated
from urllib.parse import unquote

from fastapi import APIRouter, Header, Request, status

from backend.api.dependencies import DocumentsDep, SettingsDep
from backend.errors import DocumentTooLarge
from backend.models.schemas import DocumentOut, ErrorResponse
from backend.models.text import RowId, clean

router = APIRouter(prefix="/api/documents", tags=["documents"])


@router.get("")
async def list_documents(documents: DocumentsDep) -> list[DocumentOut]:
    """Your documents, the newest first."""
    return [DocumentOut.model_validate(item, from_attributes=True) for item in documents.all()]


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={
        413: {"model": ErrorResponse, "description": "Too many megabytes or pages"},
        422: {"model": ErrorResponse, "description": "Not a PDF, damaged, locked or a scan"},
    },
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}},
        }
    },
)
async def add_document(
    request: Request,
    documents: DocumentsDep,
    settings: SettingsDep,
    x_file_name: Annotated[
        str, Header(description="The name of the file, percent-encoded.", max_length=2000)
    ],
) -> DocumentOut:
    """Add a PDF. JARVIS keeps its text, not the file. The same file is not added twice."""
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > settings.max_document_mb * 1_000_000:
            raise DocumentTooLarge(
                f"This file is larger than {settings.max_document_mb} MB.",
                "Split it, or raise JARVIS_MAX_DOCUMENT_MB.",
            )
    document = await documents.add(clean(unquote(x_file_name)), bytes(data))
    return DocumentOut.model_validate(document, from_attributes=True)


@router.delete(
    "/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"model": ErrorResponse}},
)
async def delete_document(document_id: RowId, documents: DocumentsDep) -> None:
    """Delete a document and everything JARVIS noted about it. Replies stay in their conversation."""
    documents.delete(document_id)

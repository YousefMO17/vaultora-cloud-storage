"""Response shapes shared by more than one group of routes."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class FileOut(BaseModel):
    """What a client may see. The object key stays internal."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    original_name: str
    size_bytes: int
    sha256: str
    content_type: str
    created_at: datetime

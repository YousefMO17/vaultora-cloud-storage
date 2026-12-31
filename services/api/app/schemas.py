"""Response shapes shared by more than one group of routes."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import Query
from pydantic import BaseModel, ConfigDict, model_validator

from .paging import LARGEST_PAGE

PageSize = Annotated[int, Query(ge=1, le=LARGEST_PAGE)]


class Changes(BaseModel):
    """A partial change. A field that is absent stays, a folder of null means top level."""

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def check_something_to_do(self):
        if not self.model_fields_set:
            raise ValueError("nothing to change")
        if "name" in self.model_fields_set and self.name is None:
            raise ValueError("a name cannot be null")
        return self

    def sent(self) -> dict:
        return self.model_dump(exclude_unset=True)


class FileOut(BaseModel):
    """What a client may see. The object key stays internal."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    folder_id: UUID | None
    original_name: str
    size_bytes: int
    sha256: str
    content_type: str
    created_at: datetime
    version: int
    changed_at: datetime

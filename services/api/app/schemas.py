"""Response shapes shared by more than one group of routes."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import Query
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .paging import LARGEST_PAGE

PageSize = Annotated[int, Query(ge=1, le=LARGEST_PAGE)]

# The largest number a PostgreSQL integer can hold.
VersionNumber = Annotated[int, Field(ge=1, le=2_147_483_647)]

# What an upload was edited from: "new", or a file and its version, such as "8413…:4".
BaseText = Annotated[str, Field(pattern=r"^(new|[0-9a-f]{8}(-[0-9a-f]{4,12}){4}:[1-9]\d{0,8})$")]
DeviceName = Annotated[str, Field(max_length=100)]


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
    # Set while this file is the second half of a conflict: the id of the first half.
    conflict_of: UUID | None

"""HTTP routes for conflicts between two edits of the same file."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict

from .conflicts import ConflictStore
from .owners import CurrentOwner
from .schemas import FileOut, VersionNumber

router = APIRouter(prefix="/api/conflicts")


class ConflictOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    base_version: int | None
    device: str
    created_at: datetime
    original: FileOut
    other: FileOut


class Decision(BaseModel):
    """What to keep, and the two versions that were looked at before deciding."""

    model_config = ConfigDict(extra="forbid")

    keep: Literal["original", "other", "both"]
    original_version: VersionNumber
    other_version: VersionNumber


def store(request: Request) -> ConflictStore:
    return request.app.state.services.conflicts


@router.get("")
def list_conflicts(request: Request, owner: CurrentOwner) -> list[ConflictOut]:
    return [ConflictOut.model_validate(conflict) for conflict in store(request).list(owner.id)]


@router.post("/{conflict_id}/resolve")
def resolve_conflict(
    request: Request, owner: CurrentOwner, conflict_id: UUID, decision: Decision
) -> FileOut:
    """The answer is the original as it is afterwards."""
    record = store(request).resolve(
        owner.id, conflict_id, decision.keep, decision.original_version, decision.other_version
    )
    return FileOut.model_validate(record)

"""Build the object graph once, for the API process and for the worker process."""

from dataclasses import dataclass

from .changes import ChangeStore
from .config import Settings
from .conflicts import ConflictStore
from .database import Database
from .files import FileService
from .folders import FolderStore
from .history import HistoryStore
from .metadata import MetadataStore
from .objects import ObjectStore
from .owners import OwnerStore
from .retention import Retention
from .trash import TrashStore
from .upload_store import UploadStore
from .uploads import UploadService


@dataclass(frozen=True)
class Services:
    database: Database
    owners: OwnerStore
    folders: FolderStore
    metadata: MetadataStore
    objects: ObjectStore
    files: FileService
    history: HistoryStore
    trash: TrashStore
    changes: ChangeStore
    conflicts: ConflictStore
    uploads: UploadService
    retention: Retention


def build_services(settings: Settings) -> Services:
    """Connect the parts. Nothing opens a connection until database.open()."""
    database = Database(settings.database_url)
    folders = FolderStore(database)
    metadata = MetadataStore(database)
    objects = ObjectStore(
        settings.s3_endpoint, settings.s3_access_key, settings.s3_secret_key, settings.s3_bucket
    )
    return Services(
        database=database,
        owners=OwnerStore(database),
        folders=folders,
        metadata=metadata,
        objects=objects,
        files=FileService(metadata, folders, objects, settings.max_upload_bytes),
        history=HistoryStore(database),
        trash=TrashStore(database),
        changes=ChangeStore(database),
        conflicts=ConflictStore(database),
        uploads=UploadService(
            UploadStore(database),
            metadata,
            folders,
            objects,
            max_bytes=settings.max_large_upload_bytes,
            part_bytes=settings.part_bytes,
            idle_seconds=settings.upload_idle_seconds,
        ),
        retention=Retention(
            database,
            objects,
            version_keep_seconds=settings.version_keep_seconds,
            trash_keep_seconds=settings.trash_keep_seconds,
        ),
    )

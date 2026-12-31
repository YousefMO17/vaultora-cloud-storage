"""Build the object graph once, for the API process and for the worker process."""

from dataclasses import dataclass

from .config import Settings
from .database import Database
from .files import FileService
from .folders import FolderStore
from .metadata import MetadataStore
from .objects import ObjectStore
from .owners import OwnerStore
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
    uploads: UploadService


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
        uploads=UploadService(
            UploadStore(database),
            metadata,
            folders,
            objects,
            max_bytes=settings.max_large_upload_bytes,
            part_bytes=settings.part_bytes,
            idle_seconds=settings.upload_idle_seconds,
        ),
    )

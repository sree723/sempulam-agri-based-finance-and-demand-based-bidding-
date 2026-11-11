from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible


@deconstructible
class PrivateIdentityStorage(FileSystemStorage):
    """Store identity files in a directory that is not exposed by MEDIA_URL."""

    def __init__(self):
        super().__init__(
            location=settings.BASE_DIR / "private_identity",
            base_url="/private-identity-not-served/",
        )


@deconstructible
class PrivateLandDocumentStorage(FileSystemStorage):
    """Keep land ownership documents outside public MEDIA_URL storage."""

    def __init__(self):
        super().__init__(
            location=settings.BASE_DIR / "private_land_documents",
            base_url="/private-land-documents-not-served/",
        )

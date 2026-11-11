from pathlib import Path

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage
from django.db import migrations

from core.storage import PrivateIdentityStorage


def move_remaining_identity_files(apps, schema_editor):
    public_storage = FileSystemStorage(location=settings.MEDIA_ROOT)
    private_storage = PrivateIdentityStorage()
    identity_root = Path(settings.MEDIA_ROOT) / "identity"
    if not identity_root.exists():
        return
    for path in identity_root.rglob("*"):
        if not path.is_file():
            continue
        name = path.relative_to(settings.MEDIA_ROOT).as_posix()
        if not private_storage.exists(name):
            with public_storage.open(name, "rb") as uploaded:
                private_storage.save(name, ContentFile(uploaded.read()))
        public_storage.delete(name)


def restore_remaining_identity_files(apps, schema_editor):
    public_storage = FileSystemStorage(location=settings.MEDIA_ROOT)
    private_storage = PrivateIdentityStorage()
    private_identity_root = Path(settings.BASE_DIR) / "private_identity" / "identity"
    if not private_identity_root.exists():
        return
    for path in private_identity_root.rglob("*"):
        if not path.is_file():
            continue
        name = path.relative_to(settings.BASE_DIR / "private_identity").as_posix()
        if not public_storage.exists(name):
            with private_storage.open(name, "rb") as uploaded:
                public_storage.save(name, ContentFile(uploaded.read()))


class Migration(migrations.Migration):
    dependencies = [("core", "0025_move_identity_documents_private")]
    operations = [migrations.RunPython(move_remaining_identity_files, restore_remaining_identity_files)]

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage
from django.db import migrations

from core.storage import PrivateLandDocumentStorage


def move_land_documents(apps, schema_editor):
    Land = apps.get_model("core", "Land")
    public_storage = FileSystemStorage(location=settings.MEDIA_ROOT)
    private_storage = PrivateLandDocumentStorage()
    database = schema_editor.connection.alias
    for land in Land.objects.using(database).exclude(land_document__isnull=True).exclude(land_document="").iterator():
        name = land.land_document.name
        if not public_storage.exists(name):
            continue
        with public_storage.open(name, "rb") as uploaded:
            private_name = private_storage.save(name, ContentFile(uploaded.read()))
        land.land_document = private_name
        land.save(using=database, update_fields=["land_document"])
        public_storage.delete(name)


def restore_land_documents(apps, schema_editor):
    Land = apps.get_model("core", "Land")
    public_storage = FileSystemStorage(location=settings.MEDIA_ROOT)
    private_storage = PrivateLandDocumentStorage()
    database = schema_editor.connection.alias
    for land in Land.objects.using(database).exclude(land_document__isnull=True).exclude(land_document="").iterator():
        name = land.land_document.name
        if private_storage.exists(name) and not public_storage.exists(name):
            with private_storage.open(name, "rb") as uploaded:
                public_storage.save(name, ContentFile(uploaded.read()))


class Migration(migrations.Migration):
    dependencies = [("core", "0027_alter_land_land_document")]
    operations = [migrations.RunPython(move_land_documents, restore_land_documents)]

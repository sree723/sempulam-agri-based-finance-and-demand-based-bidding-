from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage
from django.db import migrations

from core.storage import PrivateIdentityStorage


def move_identity_documents(apps, schema_editor):
    Farmer = apps.get_model("core", "Farmer")
    Investor = apps.get_model("core", "Investor")
    old_storage = FileSystemStorage(location=settings.MEDIA_ROOT)
    private_storage = PrivateIdentityStorage()
    database = schema_editor.connection.alias

    for model, field_name in ((Farmer, "aadhaar_image"), (Investor, "identity_document")):
        for profile in model.objects.using(database).exclude(**{f"{field_name}__isnull": True}).exclude(**{field_name: ""}).iterator():
            old_name = getattr(profile, field_name).name
            if not old_storage.exists(old_name):
                continue
            with old_storage.open(old_name, "rb") as uploaded:
                private_name = private_storage.save(old_name, ContentFile(uploaded.read()))
            # The database is pointed at the protected copy before removing the
            # publicly served copy from MEDIA_ROOT.
            setattr(profile, field_name, private_name)
            profile.save(using=database, update_fields=[field_name])
            old_storage.delete(old_name)


def restore_identity_documents(apps, schema_editor):
    Farmer = apps.get_model("core", "Farmer")
    Investor = apps.get_model("core", "Investor")
    old_storage = FileSystemStorage(location=settings.MEDIA_ROOT)
    private_storage = PrivateIdentityStorage()
    database = schema_editor.connection.alias

    for model, field_name in ((Farmer, "aadhaar_image"), (Investor, "identity_document")):
        for profile in model.objects.using(database).exclude(**{f"{field_name}__isnull": True}).exclude(**{field_name: ""}).iterator():
            name = getattr(profile, field_name)
            if private_storage.exists(name) and not old_storage.exists(name):
                with private_storage.open(name, "rb") as uploaded:
                    old_storage.save(name, ContentFile(uploaded.read()))


class Migration(migrations.Migration):
    dependencies = [("core", "0024_buyerprofile_identity_document_and_more")]
    operations = [migrations.RunPython(move_identity_documents, restore_identity_documents)]

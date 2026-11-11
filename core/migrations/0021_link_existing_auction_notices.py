from django.db import migrations


def link_existing_auction_notices(apps, schema_editor):
    BuyerRequirement = apps.get_model("core", "BuyerRequirement")
    Notification = apps.get_model("core", "Notification")
    database = schema_editor.connection.alias
    for requirement in BuyerRequirement.objects.using(database).filter(open_bidding=True):
        event_description = (
            f"Need: {requirement.quantity_kg} kg in "
            f"{requirement.delivery_location}."
        )
        Notification.objects.using(database).filter(
            title=f"Upcoming {requirement.crop_name} auction",
            message__contains=event_description,
            target_url="",
        ).update(
            target_url=f"/buyer/marketplace/{requirement.id}/auction/"
        )


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0020_auction_agreement_notifications"),
    ]

    operations = [
        migrations.RunPython(
            link_existing_auction_notices,
            migrations.RunPython.noop,
        ),
    ]

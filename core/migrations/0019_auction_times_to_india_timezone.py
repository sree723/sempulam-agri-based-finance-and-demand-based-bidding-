from datetime import timedelta

from django.db import migrations


INDIA_OFFSET = timedelta(hours=5, minutes=30)


def shift_auction_times_to_india(apps, schema_editor):
    BuyerRequirement = apps.get_model("core", "BuyerRequirement")
    database = schema_editor.connection.alias
    for requirement in BuyerRequirement.objects.using(database).all().iterator():
        fields_to_update = []
        if requirement.bidding_start:
            requirement.bidding_start -= INDIA_OFFSET
            fields_to_update.append("bidding_start")
        if requirement.bidding_deadline:
            requirement.bidding_deadline -= INDIA_OFFSET
            fields_to_update.append("bidding_deadline")
        if fields_to_update:
            requirement.save(using=database, update_fields=fields_to_update)


def restore_utc_times(apps, schema_editor):
    BuyerRequirement = apps.get_model("core", "BuyerRequirement")
    database = schema_editor.connection.alias
    for requirement in BuyerRequirement.objects.using(database).all().iterator():
        fields_to_update = []
        if requirement.bidding_start:
            requirement.bidding_start += INDIA_OFFSET
            fields_to_update.append("bidding_start")
        if requirement.bidding_deadline:
            requirement.bidding_deadline += INDIA_OFFSET
            fields_to_update.append("bidding_deadline")
        if fields_to_update:
            requirement.save(using=database, update_fields=fields_to_update)


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0018_buyerrequirement_bidding_start"),
    ]

    operations = [
        migrations.RunPython(shift_auction_times_to_india, restore_utc_times),
    ]

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0019_auction_times_to_india_timezone"),
    ]

    operations = [
        migrations.AddField(
            model_name="cropbid",
            name="accepted_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="notification",
            name="target_url",
            field=models.CharField(blank=True, max_length=255),
        ),
    ]

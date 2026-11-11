# Generated manually for jointly approved investor and farmer crop offers.
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0012_alter_buyerrequirement_status"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="cropbid",
            name="one_bid_per_farmer_requirement",
        ),
        migrations.AddField(
            model_name="cropbid",
            name="investor",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="crop_bids",
                to="core.investor",
            ),
        ),
        migrations.AddField(
            model_name="cropbid",
            name="crop",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="buyer_bids",
                to="core.crop",
            ),
        ),
        migrations.AlterField(
            model_name="cropbid",
            name="status",
            field=models.CharField(
                choices=[
                    ("awaiting_farmer", "Waiting for farmer approval"),
                    ("pending", "Pending"),
                    ("accepted", "Accepted"),
                    ("declined", "Declined"),
                ],
                default="pending",
                max_length=16,
            ),
        ),
        migrations.AddConstraint(
            model_name="cropbid",
            constraint=models.UniqueConstraint(
                condition=models.Q(investor__isnull=True),
                fields=("requirement", "farmer"),
                name="one_farmer_bid_per_requirement",
            ),
        ),
        migrations.AddConstraint(
            model_name="cropbid",
            constraint=models.UniqueConstraint(
                condition=models.Q(investor__isnull=False),
                fields=("requirement", "investor"),
                name="one_investor_bid_per_requirement",
            ),
        ),
    ]

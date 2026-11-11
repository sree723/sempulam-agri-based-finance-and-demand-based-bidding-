from django.db import migrations


def link_existing_sale_notices(apps, schema_editor):
    CropBid = apps.get_model("core", "CropBid")
    Notification = apps.get_model("core", "Notification")
    database = schema_editor.connection.alias

    for bid in CropBid.objects.using(database).filter(status="accepted").select_related(
        "requirement__buyer", "farmer", "investor"
    ):
        agreement_url = f"/buyer/crop-sale/{bid.id}/agreement/"
        acceptance_notices = []
        participants = [bid.farmer.user_id]
        if bid.investor_id:
            participants.append(bid.investor.user_id)
        for user_id in participants:
            notice = Notification.objects.using(database).filter(
                recipient_id=user_id,
                title__in=["Buyer updated your offer", "Buyer updated your joint offer"],
                message__contains=f"Your offer for {bid.requirement.crop_name} was accepted.",
                target_url="",
            ).order_by("-created_at").first()
            if notice:
                notice.target_url = agreement_url
                notice.save(using=database, update_fields=["target_url"])
                acceptance_notices.append(notice)

        if bid.accepted_at is None and acceptance_notices:
            bid.accepted_at = max(notice.created_at for notice in acceptance_notices)
            bid.save(using=database, update_fields=["accepted_at"])

        title = (
            "Auction offer accepted — sale agreement ready"
            if bid.requirement.open_bidding
            else "Crop offer accepted — sale agreement ready"
        )
        buyer = bid.requirement.buyer
        if not Notification.objects.using(database).filter(
            recipient_id=buyer.user_id,
            title=title,
            target_url=agreement_url,
        ).exists():
            Notification.objects.using(database).create(
                recipient_id=buyer.user_id,
                title=title,
                message=(
                    f"The accepted offer for {bid.requirement.crop_name} is "
                    f"{bid.quantity_kg} kg at INR {bid.price_per_kg}/kg. "
                    "Open the sale agreement for the accepted terms and time."
                ),
                target_url=agreement_url,
            )


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0021_link_existing_auction_notices"),
    ]

    operations = [
        migrations.RunPython(
            link_existing_sale_notices,
            migrations.RunPython.noop,
        ),
    ]

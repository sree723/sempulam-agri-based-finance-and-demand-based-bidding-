
from decimal import Decimal, InvalidOperation
from datetime import date, timedelta
from functools import wraps
import json
import mimetypes
from pathlib import Path

from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.db.models import Exists, OuterRef, Prefetch, Q, Sum
from django.http import FileResponse, HttpResponseForbidden, JsonResponse
from django.urls import reverse
from django.views.decorators.http import require_GET
from django.views.decorators.http import require_POST
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from .forms import (
    FarmerForm, LandForm, CropForm, InvestorForm, BuyerRegistrationForm,
    FarmerVerificationResubmissionForm, InvestorVerificationResubmissionForm,
    BuyerVerificationResubmissionForm,
    BuyerRequirementForm, BuyerAuctionScheduleForm, CropSaleAuctionForm, LandTenureUpdateForm,
    CropBidForm, JointCropBidForm, CropAuctionRevisionForm,
    InvestmentPaymentForm, CropInsurancePolicyForm, SempulamInsuranceApplicationForm,
)
from .models import (
    Farmer,
    Land,
    Crop,
    Investor,
    BuyerProfile,
    BuyerRequirement,
    CropSaleAuction,
    CropSaleAuctionBid,
    CropBid,
    CropBidRevision,
    InvestmentRequest,
    InvestmentNegotiation,
    Notification,
    InvestmentPayment,
    CropInsurancePolicy,
    SempulamInsuranceApplication,
)
from .ml.price_forecast import (
    estimate_gross_sales,
    is_crop_supported,
    get_monthly_price_trend,
    get_price_forecast,
)


# --------------------------------------------------
# HELPERS
# --------------------------------------------------

def valid_percentage(value):
    try:
        percentage = Decimal(str(value))
        return (
            percentage.is_finite()
            and Decimal("0") <= percentage <= Decimal("100")
        )
    except (InvalidOperation, TypeError, ValueError):
        return False


def valid_amount(value):
    try:
        amount = Decimal(str(value))
        return amount.is_finite() and amount > Decimal("0")
    except (InvalidOperation, TypeError, ValueError):
        return False


def shares_add_to_100(farmer_share, investor_share):
    try:
        return (
            Decimal(str(farmer_share))
            + Decimal(str(investor_share))
            == Decimal("100")
        )
    except (InvalidOperation, TypeError, ValueError):
        return False


def get_farmer_or_none(user):
    if not user or not user.is_authenticated:
        return None
    return Farmer.objects.filter(user=user).first()


def get_investor_or_none(user):
    if not user or not user.is_authenticated:
        return None
    return Investor.objects.filter(user=user).first()


def get_buyer_or_none(user):
    if not user or not user.is_authenticated:
        return None
    return BuyerProfile.objects.filter(user=user).first()


def get_account_verification_profile(user):
    return (
        get_farmer_or_none(user)
        or get_investor_or_none(user)
        or get_buyer_or_none(user)
    )


def require_verified_account(request, profile):
    if profile and profile.verification_status == "verified":
        return True
    messages.warning(
        request,
        "Staff must review your identity document before you can post, bid, or accept a deal.",
    )
    return False


def auction_voice_turn(request, auction_kind, auction_id):
    """Give one verified participant a short, shared microphone turn."""
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Sign in to join the auction."}, status=403)
    if auction_kind not in {"buyer", "seller"}:
        return JsonResponse({"error": "Unknown auction type."}, status=404)

    now = timezone.now()
    if auction_kind == "buyer":
        model = BuyerRequirement
        lookup = {"id": auction_id, "open_bidding": True}
        role_profile = get_farmer_or_none(request.user) or get_investor_or_none(request.user)
        can_bid_role = bool(role_profile and role_profile.verification_status == "verified")
    else:
        model = CropSaleAuction
        lookup = {"id": auction_id}
        role_profile = get_buyer_or_none(request.user)
        can_bid_role = bool(role_profile and role_profile.verification_status == "verified")

    if request.method == "GET":
        auction = get_object_or_404(model, **lookup)
    elif request.method == "POST":
        with transaction.atomic():
            auction = get_object_or_404(model.objects.select_for_update(), **lookup)
            now = timezone.now()
            open_now = (
                auction.status == "open"
                and (not auction.bidding_start or auction.bidding_start <= now)
                and auction.bidding_deadline
                and auction.bidding_deadline > now
            )
            action = request.POST.get("action")
            if action == "claim":
                if not can_bid_role or not open_now:
                    return JsonResponse({"error": "Only a verified bidder can take a voice turn while bidding is open."}, status=403)
                active = auction.voice_turn_user_id and auction.voice_turn_expires_at and auction.voice_turn_expires_at > now
                if active and auction.voice_turn_user_id != request.user.id:
                    return JsonResponse({"locked": True, "mine": False, "message": "Another bidder has the microphone. Your turn will be available shortly."}, status=409)
                auction.voice_turn_user = request.user
                auction.voice_turn_expires_at = now + timedelta(seconds=25)
                auction.save(update_fields=["voice_turn_user", "voice_turn_expires_at"])
            elif action == "release":
                if auction.voice_turn_user_id == request.user.id:
                    auction.voice_turn_user = None
                    auction.voice_turn_expires_at = None
                    auction.save(update_fields=["voice_turn_user", "voice_turn_expires_at"])
            else:
                return JsonResponse({"error": "Choose claim or release."}, status=400)
    else:
        return JsonResponse({"error": "Method not allowed."}, status=405)

    if auction_kind == "buyer":
        is_buyer_owner = bool(
            get_buyer_or_none(request.user)
            and auction.buyer_id == get_buyer_or_none(request.user).id
        )
        allowed_view = bool(role_profile or is_buyer_owner)
    else:
        is_seller = bool(
            get_farmer_or_none(request.user)
            and auction.seller_farmer_id == get_farmer_or_none(request.user).id
        ) or bool(
            get_investor_or_none(request.user)
            and auction.seller_investor_id == get_investor_or_none(request.user).id
        )
        allowed_view = bool(role_profile or is_seller)
    if not allowed_view:
        return JsonResponse({"error": "This auction is not available to this account."}, status=403)

    locked = bool(
        auction.voice_turn_user_id
        and auction.voice_turn_expires_at
        and auction.voice_turn_expires_at > timezone.now()
    )
    return JsonResponse({
        "locked": locked,
        "mine": locked and auction.voice_turn_user_id == request.user.id,
        "seconds_remaining": max(0, int((auction.voice_turn_expires_at - timezone.now()).total_seconds())) if locked else 0,
        "message": "You have the microphone." if locked and auction.voice_turn_user_id == request.user.id else "Another bidder has the microphone." if locked else "The microphone is available.",
    })


def _auction_voice_turn_held_by_other(auction, user, now=None):
    now = now or timezone.now()
    return bool(
        auction.voice_turn_user_id
        and auction.voice_turn_user_id != user.id
        and auction.voice_turn_expires_at
        and auction.voice_turn_expires_at > now
    )


def _release_auction_voice_turn(auction, user):
    if auction.voice_turn_user_id == user.id:
        auction.voice_turn_user = None
        auction.voice_turn_expires_at = None
        auction.save(update_fields=["voice_turn_user", "voice_turn_expires_at"])


def account_verification_queue():
    """Build a common staff queue from the three account profile tables."""
    rows = []
    for role, queryset in (
        ("Farmer", Farmer.objects.select_related("user")),
        ("Investor", Investor.objects.select_related("user")),
        ("Buyer", BuyerProfile.objects.select_related("user")),
    ):
        for profile in queryset.filter(verification_status__in=["pending", "needs_update"]):
            profile.review_role = role
            profile.review_name = getattr(profile, "business_name", "") or profile.name
            if role == "Farmer":
                profile.review_document = profile.aadhaar_image
                profile.review_document_number = profile.aadhaar_number
                profile.review_document_type = "Aadhaar"
            elif role == "Investor":
                profile.review_document = profile.identity_document
                profile.review_document_number = profile.identity_number
                profile.review_document_type = profile.get_identity_document_type_display()
            else:
                profile.review_document = profile.identity_document
                profile.review_document_number = profile.identity_document_number
                profile.review_document_type = profile.get_identity_document_type_display()
            rows.append(profile)
    return sorted(rows, key=lambda profile: (profile.verification_status != "needs_update", profile.created_at))


def notify_user(user, title, message, investment_request=None, target_url=""):
    if user:
        return Notification.objects.create(
            recipient=user,
            investment_request=investment_request,
            title=title,
            message=message,
            target_url=target_url,
        )


def buyer_request_url(requirement):
    if requirement.open_bidding:
        return reverse("auction_room", args=[requirement.id])
    return reverse("buyer_marketplace")


def staff_portal_required(view_func):
    @wraps(view_func)
    def wrapped(request, *args, **kwargs):
        if not (
            request.user.is_authenticated
            and request.user.is_staff
            and request.session.get("staff_portal_authenticated")
        ):
            return redirect("staff_portal_login")
        return view_func(request, *args, **kwargs)
    return wrapped


def investment_request_queryset():
    return InvestmentRequest.objects.select_related(
        "investor",
        "investor__user",
        "crop",
        "crop__land",
        "crop__land__farmer",
        "crop__land__farmer__user",
    )


def add_crop_price_estimates(crops):
    """Attach harvest-date price and gross-sales estimates to crop objects."""
    for crop in crops:
        forecast = get_price_forecast(
            crop.crop_name,
            crop.expected_harvest_date,
            crop.land.state,
        )
        crop.price_forecast = forecast
        crop.gross_sales_estimate = estimate_gross_sales(
            forecast,
            crop.expected_quantity,
        )
    return crops


# --------------------------------------------------
# HOME
# --------------------------------------------------

def home(request):
    snapshot_path = Path(__file__).resolve().parent / "static" / "core" / "data" / "market_price_snapshot.json"
    price_snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    price_snapshot["prices"].sort(
        key=lambda item: (
            0 if is_crop_supported(item["crop"]) else 1,
            0 if item["crop"].casefold() == "paddy(common)" else
            1 if item["crop"].casefold().startswith("paddy") else 2,
            item["crop"].casefold(),
        )
    )
    buyer_requests = BuyerRequirement.objects.filter(
        status="open", delivery_date__gte=timezone.localdate()
    ).select_related("buyer").order_by("delivery_date", "-created_at")[:3]
    auction_now = timezone.now()
    rice_auctions = BuyerRequirement.objects.filter(
        status="open",
        open_bidding=True,
        bidding_start__isnull=False,
        bidding_deadline__gt=auction_now,
    ).filter(
        Q(crop_name__icontains="rice") | Q(crop_name__icontains="paddy")
    ).select_related("buyer").order_by("bidding_start", "delivery_date")[:4]
    return render(request, "core/home.html", {
        "price_snapshot": price_snapshot,
        "buyer_requests": buyer_requests,
        "rice_auctions": rice_auctions,
        "auction_now": auction_now,
    })


@require_GET
def crop_price_forecast_trend(request):
    crop = request.GET.get("crop", "").strip()
    if not crop or len(crop) > 100:
        return JsonResponse({"available": False}, status=400)
    trend = get_monthly_price_trend(crop)
    if not trend:
        return JsonResponse({"available": False}, status=404)
    return JsonResponse({"available": True, **trend})


@require_GET
def crop_price_forecast(request):
    crop = request.GET.get("crop", "").strip()
    state = request.GET.get("state", "").strip()
    harvest_date = request.GET.get("harvest_date", "").strip()
    if not crop or len(crop) > 100 or not state or len(state) > 100:
        return JsonResponse({"available": False, "message": "Enter a crop name to see its forecast."}, status=400)
    try:
        harvest_date = date.fromisoformat(harvest_date)
    except (TypeError, ValueError):
        return JsonResponse({"available": False, "message": "Choose an expected harvest date."}, status=400)
    forecast = get_price_forecast(crop, harvest_date, state)
    if not forecast:
        return JsonResponse({"available": False, "message": "A forecast is not available for this crop in the trained model."}, status=404)
    return JsonResponse({"available": True, **forecast})


@require_GET
def live_auction_updates(request):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Sign in to view live offers."}, status=403)
    farmer_profile = get_farmer_or_none(request.user)
    investor_profile = get_investor_or_none(request.user)
    buyer_profile = get_buyer_or_none(request.user)
    if not (farmer_profile or investor_profile or buyer_profile):
        return JsonResponse({"error": "Sign in to a Sempulam account to view live offers."}, status=403)
    raw_ids = request.GET.get("ids", "")
    try:
        requirement_ids = [int(value) for value in raw_ids.split(",") if value][:50]
    except ValueError:
        return JsonResponse({"error": "Invalid auction list."}, status=400)
    if not requirement_ids:
        return JsonResponse({"auctions": []})
    auctions = BuyerRequirement.objects.filter(
        id__in=requirement_ids,
        status__in=["open", "closed", "filled"],
        open_bidding=True,
    ).order_by("id")
    if buyer_profile and not (farmer_profile or investor_profile):
        auctions = auctions.filter(buyer=buyer_profile)
    payload = []
    for auction in auctions:
        bids = CropBid.objects.filter(
            requirement=auction, status__in=["pending", "accepted"]
        ).select_related("farmer", "investor", "crop", "crop__land").prefetch_related(
            "revisions"
        ).order_by("price_per_kg", "created_at")
        serialized_bids = []
        leading_id = None
        for bid in bids:
            if bid.status == "pending" and leading_id is None:
                leading_id = bid.id
            seller_name = (
                f"{bid.investor.name} + {bid.farmer.name}"
                if bid.investor_id else bid.farmer.name
            )
            serialized_bids.append({
                "id": bid.id,
                "seller": seller_name,
                "seller_type": "Farmer + investor" if bid.investor_id else "Farmer",
                "location": bid.crop.land.location if bid.crop_id else "",
                "price": str(bid.price_per_kg),
                "quantity": str(bid.quantity_kg),
                "status": bid.status,
                "created_at": timezone.localtime(bid.created_at).strftime("%d %b, %H:%M"),
                "history": [
                    {
                        "price": str(revision.price_per_kg),
                        "quantity": str(revision.quantity_kg),
                        "created_at": timezone.localtime(revision.created_at).strftime("%d %b, %H:%M"),
                    }
                    for revision in bid.revisions.all()
                ],
            })
        now = timezone.now()
        started = not auction.bidding_start or auction.bidding_start <= now
        deadline_passed = not auction.bidding_deadline or auction.bidding_deadline <= now
        state = (
            "closed" if auction.status in {"closed", "filled"} or deadline_passed
            else "scheduled" if not started
            else "open"
        )
        payload.append({
            "id": auction.id,
            "state": state,
            "starts": timezone.localtime(auction.bidding_start).strftime("%d %b, %H:%M") if auction.bidding_start else "",
            "closes": timezone.localtime(auction.bidding_deadline).strftime("%d %b, %H:%M") if auction.bidding_deadline else "",
            "leading_bid_id": leading_id,
            "bids": serialized_bids,
            "updated_at": timezone.localtime(now).strftime("%H:%M:%S"),
        })
    return JsonResponse({"auctions": payload})


def _seller_auction_crops(farmer=None, investor=None):
    if farmer:
        return Crop.objects.filter(land__farmer=farmer).select_related(
            "land", "land__farmer"
        )
    if investor:
        return Crop.objects.filter(
            investment_requests__investor=investor,
            investment_requests__status="accepted",
            investment_requests__agreement_confirmed_by_farmer=True,
            investment_requests__agreement_confirmed_by_investor=True,
        ).select_related("land", "land__farmer").distinct()
    return Crop.objects.none()


def seller_auction_marketplace(request):
    if not request.user.is_authenticated:
        return redirect("buyer_login")
    farmer = get_farmer_or_none(request.user)
    investor = get_investor_or_none(request.user)
    buyer = get_buyer_or_none(request.user)
    if not (farmer or investor or buyer):
        return redirect("home")

    eligible_crops = _seller_auction_crops(farmer=farmer, investor=None if farmer else investor)
    active_crop_ids = CropSaleAuction.objects.filter(
        status__in=["awaiting_farmer", "review", "open"]
    ).values_list("crop_id", flat=True)
    eligible_crops = eligible_crops.exclude(id__in=active_crop_ids)
    form = CropSaleAuctionForm(eligible_crops=eligible_crops)

    if request.method == "POST":
        if not (farmer or investor):
            messages.error(request, "Only a farmer or confirmed investor partner can list a crop for auction.")
            return redirect("seller_auction_marketplace")
        if not require_verified_account(request, farmer or investor):
            return redirect("seller_auction_marketplace")
        form = CropSaleAuctionForm(request.POST, eligible_crops=eligible_crops)
        if form.is_valid():
            auction = form.save(commit=False)
            crop = form.cleaned_data["crop"]
            auction.crop = crop
            auction.seller_farmer = crop.land.farmer
            if investor and not farmer:
                auction.seller_investor = investor
                auction.status = "awaiting_farmer"
            else:
                auction.status = "review"
            try:
                with transaction.atomic():
                    auction.save()
            except IntegrityError:
                messages.error(request, "This crop already has an active auction or review request.")
                return redirect("seller_auction_marketplace")
            if auction.status == "awaiting_farmer":
                notify_user(
                    auction.seller_farmer.user,
                    "Investor wants to auction your crop",
                    f"{investor.name} proposed a joint auction for {crop.crop_name}. Review it in your farmer dashboard before staff review.",
                    target_url=reverse("farmer_dashboard") + "#seller-auctions-review",
                )
                messages.success(request, "Your joint listing was sent to the farmer for approval.")
            else:
                messages.success(request, "Your crop listing was sent to staff for review.")
            return redirect("seller_auction_marketplace")

    now = timezone.now()
    expired_ids = list(CropSaleAuction.objects.filter(
        status="open", bidding_deadline__lte=now
    ).values_list("id", flat=True)[:100])
    for auction_id in expired_ids:
        finalize_crop_sale_auction(auction_id)

    open_auctions = CropSaleAuction.objects.filter(
        status="open"
    ).select_related(
        "crop", "crop__land", "seller_farmer", "seller_investor"
    ).prefetch_related("bids").order_by("bidding_deadline")
    own_auctions = CropSaleAuction.objects.none()
    if farmer:
        own_auctions = own_auctions | CropSaleAuction.objects.filter(seller_farmer=farmer)
    if investor:
        own_auctions = own_auctions | CropSaleAuction.objects.filter(seller_investor=investor)
    return render(request, "core/seller_auction_marketplace.html", {
        "farmer": farmer,
        "investor": investor,
        "buyer": buyer,
        "form": form,
        "eligible_crop_count": eligible_crops.count(),
        "open_auctions": open_auctions,
        "own_auctions": own_auctions.select_related(
            "crop", "crop__land", "seller_farmer", "seller_investor"
        ).order_by("-created_at")[:12],
        "notifications": Notification.objects.filter(
            recipient=request.user, is_read=False
        ).order_by("-created_at")[:8],
        "now": timezone.now(),
    })


def finalize_crop_sale_auction(auction_id):
    """Award an expired ascending auction once, and notify its parties."""
    winner = None
    with transaction.atomic():
        auction = get_object_or_404(
            CropSaleAuction.objects.select_for_update().select_related(
                "crop", "seller_farmer__user", "seller_investor__user"
            ),
            id=auction_id,
        )
        now = timezone.now()
        if auction.status != "open" or auction.bidding_deadline > now:
            return auction
        winner = auction.bids.select_related("buyer__user").order_by(
            "-amount_per_kg", "created_at"
        ).first()
        auction.status = "awarded" if winner else "unsold"
        auction.awarded_at = now
        auction.save(update_fields=["status", "awarded_at"])

    room_url = reverse("seller_auction_room", args=[auction.id])
    if winner:
        agreement_url = reverse("seller_auction_agreement", args=[auction.id])
        price_text = f"INR {winner.amount_per_kg}/kg"
        notify_user(
            auction.seller_farmer.user,
            "Your crop auction has a winner",
            f"{winner.buyer.name} won {auction.crop.crop_name} at {price_text}. Open the sale agreement for the accepted terms.",
            target_url=agreement_url,
        )
        if auction.seller_investor_id:
            notify_user(
                auction.seller_investor.user,
                "Your joint crop auction has a winner",
                f"{winner.buyer.name} won {auction.crop.crop_name} at {price_text}. Open the sale agreement for the accepted terms.",
                target_url=agreement_url,
            )
        notify_user(
            winner.buyer.user,
            "You won the crop auction",
            f"Your highest bid of {price_text} won {auction.crop.crop_name}. Open the sale agreement for delivery details.",
            target_url=agreement_url,
        )
        bidder_users = User.objects.filter(
            crop_auction_bids__auction=auction
        ).exclude(id=winner.buyer.user_id).distinct()
        Notification.objects.bulk_create([
            Notification(
                recipient=user,
                title="Crop auction ended",
                message=f"The {auction.crop.crop_name} auction ended. Another buyer placed the winning bid.",
                target_url=room_url,
            )
            for user in bidder_users.iterator()
        ])
    else:
        notice = f"The {auction.crop.crop_name} auction ended without a bid."
        notify_user(auction.seller_farmer.user, "Crop auction ended without bids", notice, target_url=room_url)
        if auction.seller_investor_id:
            notify_user(auction.seller_investor.user, "Crop auction ended without bids", notice, target_url=room_url)
    return auction


@login_required
def seller_auction_room(request, auction_id):
    if not (get_farmer_or_none(request.user) or get_investor_or_none(request.user) or get_buyer_or_none(request.user)):
        return redirect("home")
    auction = get_object_or_404(
        CropSaleAuction.objects.select_related(
            "crop", "crop__land", "seller_farmer", "seller_investor"
        ),
        id=auction_id,
        status__in=["open", "awarded", "unsold", "cancelled"],
    )
    if auction.status == "open" and auction.bidding_deadline <= timezone.now():
        auction = finalize_crop_sale_auction(auction.id)
    top_bid = auction.bids.select_related("buyer").order_by(
        "-amount_per_kg", "created_at"
    ).first()
    bids = list(auction.bids.select_related("buyer").order_by("-amount_per_kg", "created_at")[:100])
    bidder_count = len({bid.buyer_id for bid in bids})
    buyer = get_buyer_or_none(request.user)
    can_bid = bool(
        buyer
        and auction.status == "open"
        and auction.bidding_start <= timezone.now() < auction.bidding_deadline
        and request.user != auction.seller_farmer.user
        and (not auction.seller_investor_id or request.user != auction.seller_investor.user)
    )
    return render(request, "core/seller_auction_room.html", {
        "auction": auction,
        "top_bid": top_bid,
        "bids": bids,
        "bid_count": len(bids),
        "bidder_count": bidder_count,
        "buyer": buyer,
        "can_bid": can_bid,
        "minimum_next_bid": (
            top_bid.amount_per_kg + auction.minimum_increment_per_kg
            if top_bid else auction.starting_price_per_kg
        ),
        "room_state": (
            "scheduled" if auction.status == "open" and auction.bidding_start > timezone.now()
            else "open" if auction.status == "open"
            else auction.status
        ),
        "notifications": Notification.objects.filter(
            recipient=request.user, is_read=False
        ).order_by("-created_at")[:8],
    })


@login_required
@require_GET
def seller_auction_live_updates(request, auction_id):
    auction = get_object_or_404(
        CropSaleAuction.objects.select_related("crop", "seller_farmer", "seller_investor"),
        id=auction_id,
        status__in=["open", "awarded", "unsold", "cancelled"],
    )
    if auction.status == "open" and auction.bidding_deadline <= timezone.now():
        auction = finalize_crop_sale_auction(auction.id)
    bids = auction.bids.select_related("buyer").order_by("-amount_per_kg", "created_at")[:100]
    top_bid = bids[0] if bids else None
    now = timezone.now()
    state = auction.status
    if state == "open" and auction.bidding_start > now:
        state = "scheduled"
    return JsonResponse({
        "state": state,
        "starts": timezone.localtime(auction.bidding_start).strftime("%d %b, %I:%M %p IST"),
        "closes": timezone.localtime(auction.bidding_deadline).strftime("%d %b, %I:%M %p IST"),
        "top_bid": str(top_bid.amount_per_kg) if top_bid else "",
        "minimum_next_bid": str(
            top_bid.amount_per_kg + auction.minimum_increment_per_kg
            if top_bid else auction.starting_price_per_kg
        ),
        "bids": [{
            "id": bid.id,
            "buyer": bid.buyer.business_name or bid.buyer.name,
            "amount": str(bid.amount_per_kg),
            "created_at": timezone.localtime(bid.created_at).strftime("%d %b, %I:%M %p IST"),
        } for bid in bids],
        "bid_count": auction.bids.count(),
        "bidder_count": auction.bids.values("buyer_id").distinct().count(),
    })


@login_required(login_url="buyer_login")
@require_POST
def place_seller_auction_bid(request, auction_id):
    buyer = get_buyer_or_none(request.user)
    if buyer is None:
        messages.error(request, "Sign in with a buyer account to bid on crops for sale.")
        return redirect("buyer_login")
    if not require_verified_account(request, buyer):
        return redirect("seller_auction_room", auction_id=auction_id)
    try:
        amount = Decimal(request.POST.get("amount_per_kg", ""))
    except (InvalidOperation, TypeError, ValueError):
        messages.error(request, "Enter a valid bid amount.")
        return redirect("seller_auction_room", auction_id=auction_id)
    if (
        not amount.is_finite()
        or amount <= 0
        or amount.quantize(Decimal("0.01")) != amount
    ):
        messages.error(request, "Enter a positive bid with no more than two decimal places.")
        return redirect("seller_auction_room", auction_id=auction_id)
    destination = reverse("seller_auction_room", args=[auction_id])
    with transaction.atomic():
        auction = get_object_or_404(
            CropSaleAuction.objects.select_for_update().select_related(
                "crop", "seller_farmer__user", "seller_investor__user"
            ),
            id=auction_id,
        )
        now = timezone.now()
        if auction.status != "open" or not auction.bidding_start <= now < auction.bidding_deadline:
            messages.error(request, "This crop auction is not currently accepting bids.")
            return redirect(destination)
        if request.user == auction.seller_farmer.user or (
            auction.seller_investor_id and request.user == auction.seller_investor.user
        ):
            messages.error(request, "Sellers cannot bid on their own crop auction.")
            return redirect(destination)
        if _auction_voice_turn_held_by_other(auction, request.user, now):
            messages.error(request, "Another buyer currently has the voice turn. Wait for them to submit or for their turn to expire.")
            return redirect(destination)
        top_bid = auction.bids.order_by("-amount_per_kg", "created_at").first()
        minimum = top_bid.amount_per_kg + auction.minimum_increment_per_kg if top_bid else auction.starting_price_per_kg
        if amount < minimum:
            messages.error(request, f"Your bid must be at least INR {minimum}/kg.")
            return redirect(destination)
        bid = CropSaleAuctionBid.objects.create(
            auction=auction, buyer=buyer, amount_per_kg=amount
        )
        _release_auction_voice_turn(auction, request.user)
        if auction.bidding_deadline - now <= timedelta(minutes=2):
            auction.bidding_deadline += timedelta(minutes=2)
            auction.save(update_fields=["bidding_deadline"])
            messages.info(request, "A last-minute bid extended the auction by two minutes.")

    room_url = reverse("seller_auction_room", args=[auction.id])
    notify_user(
        auction.seller_farmer.user,
        "New buyer bid on your crop",
        f"{buyer.name} bid INR {amount}/kg for {auction.crop.crop_name}.",
        target_url=room_url,
    )
    if auction.seller_investor_id:
        notify_user(
            auction.seller_investor.user,
            "New bid on your joint crop auction",
            f"{buyer.name} bid INR {amount}/kg for {auction.crop.crop_name}.",
            target_url=room_url,
        )
    messages.success(request, f"Your bid of INR {amount}/kg is now recorded.")
    return redirect(destination)


@login_required
def seller_auction_agreement(request, auction_id):
    auction = get_object_or_404(
        CropSaleAuction.objects.select_related(
            "crop", "crop__land", "seller_farmer", "seller_investor",
        ),
        id=auction_id,
        status="awarded",
    )
    winner_bid = auction.bids.select_related("buyer").order_by(
        "-amount_per_kg", "created_at"
    ).first()
    buyer = get_buyer_or_none(request.user)
    farmer = get_farmer_or_none(request.user)
    investor = get_investor_or_none(request.user)
    is_party = (
        (buyer and winner_bid and buyer.id == winner_bid.buyer_id)
        or (farmer and farmer.id == auction.seller_farmer_id)
        or (investor and investor.id == auction.seller_investor_id)
    )
    if not is_party:
        return HttpResponseForbidden("This sale agreement is available only to its buyer and sellers.")
    return render(request, "core/seller_auction_agreement.html", {
        "auction": auction,
        "winner_bid": winner_bid,
        "buyer": winner_bid.buyer if winner_bid else None,
        "total_value": auction.quantity_kg * winner_bid.amount_per_kg if winner_bid else Decimal("0"),
    })


@login_required(login_url="farmer_login")
@require_POST
def review_investor_sale_auction(request, auction_id, action):
    farmer = get_farmer_or_none(request.user)
    if farmer is None or action not in {"approve", "decline"}:
        return redirect("farmer_dashboard")
    if not require_verified_account(request, farmer):
        return redirect("farmer_dashboard")
    auction = get_object_or_404(
        CropSaleAuction.objects.select_related("crop", "seller_investor__user"),
        id=auction_id,
        seller_farmer=farmer,
        status="awaiting_farmer",
    )
    if action == "approve":
        auction.status = "review"
        auction.save(update_fields=["status"])
        notify_user(
            auction.seller_investor.user,
            "Farmer approved the joint crop auction",
            f"The farmer approved your auction for {auction.crop.crop_name}. It is now waiting for staff review.",
            target_url=reverse("seller_auction_marketplace"),
        )
        messages.success(request, "Joint crop auction approved and sent to staff review.")
    else:
        auction.status = "cancelled"
        auction.save(update_fields=["status"])
        notify_user(
            auction.seller_investor.user,
            "Farmer declined the joint crop auction",
            f"The farmer did not approve the auction for {auction.crop.crop_name}.",
            target_url=reverse("seller_auction_marketplace"),
        )
        messages.info(request, "The joint crop auction was declined.")
    return redirect("farmer_dashboard")


# --------------------------------------------------
# FARMER REGISTRATION
# --------------------------------------------------

def register_farmer(request):
    # Always allow visitors to open the farmer registration page.
    # If a new account is successfully created, login(request, user)
    # switches the session to that newly created account.
    if request.method == "POST":
        form = FarmerForm(request.POST, request.FILES)

        if form.is_valid():
            username = form.cleaned_data["username"]
            password = form.cleaned_data["password"]

            if User.objects.filter(username=username).exists():
                form.add_error("username", "This username is already taken.")
            else:
                with transaction.atomic():
                    user = User.objects.create_user(
                        username=username,
                        password=password,
                        email=form.cleaned_data["email"],
                    )

                    farmer = form.save(commit=False)
                    farmer.user = user
                    farmer.save()

                login(request, user)
                request.session["farmer_id"] = farmer.id

                return redirect("register_land", farmer_id=farmer.id)
    else:
        form = FarmerForm()

    return render(request, "core/register.html", {"form": form})


# --------------------------------------------------
# LAND REGISTRATION
# --------------------------------------------------

@login_required
def register_land(request, farmer_id):
    farmer = get_object_or_404(Farmer, id=farmer_id)

    if farmer.user_id != request.user.id:
        messages.error(
            request,
            "You cannot register land for another farmer.",
        )
        return redirect("farmer_dashboard")

    if request.method == "POST":
        form = LandForm(request.POST, request.FILES)

        if form.is_valid():
            land = form.save(commit=False)
            land.farmer = farmer
            land.save()

            messages.success(request, "Land registered successfully.")
            return redirect("register_crop", land_id=land.id)
    else:
        form = LandForm()

    return render(
        request,
        "core/register_land.html",
        {"form": form, "farmer": farmer},
    )


@login_required(login_url="farmer_login")
def view_land_document(request, land_id):
    farmer = get_farmer_or_none(request.user)
    if farmer is None:
        return HttpResponseForbidden("Only the registered farmer can view this land document.")
    land = get_object_or_404(Land, id=land_id, farmer=farmer)
    if not land.land_document:
        messages.error(request, "No ownership document was uploaded for this land.")
        return redirect("farmer_dashboard")
    filename = Path(land.land_document.name).name
    content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    if content_type not in {"application/pdf", "image/jpeg", "image/png"}:
        return HttpResponseForbidden("This land document format cannot be previewed.")
    response = FileResponse(land.land_document.open("rb"), content_type=content_type)
    response["Content-Disposition"] = f'inline; filename="{filename}"'
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store"
    return response


@login_required(login_url="farmer_login")
def update_land_tenure(request, land_id):
    farmer = get_farmer_or_none(request.user)
    if farmer is None:
        return redirect("farmer_login")
    land = get_object_or_404(Land, id=land_id, farmer=farmer)
    form = LandTenureUpdateForm(request.POST or None, request.FILES or None, instance=land)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Land type and supporting document updated. You can now select crops from this plot for insurance forms.")
        return redirect("farmer_dashboard")
    return render(request, "core/update_land_tenure.html", {"land": land, "form": form})


# --------------------------------------------------
# ADD CROP
# --------------------------------------------------

@login_required
def add_crop(request, land_id):
    farmer = get_farmer_or_none(request.user)

    if farmer is None:
        messages.error(
            request,
            "This account is not linked to a farmer profile.",
        )
        return redirect("farmer_login")

    land = get_object_or_404(Land, id=land_id, farmer=farmer)

    if request.method == "POST":
        form = CropForm(request.POST)

        if form.is_valid():
            crop = form.save(commit=False)
            crop.land = land
            crop.save()

            messages.success(request, "Crop registered successfully.")
            return redirect("farmer_dashboard")
    else:
        form = CropForm()

    return render(
        request,
        "core/add_crop.html",
        {"form": form, "land": land},
    )


@login_required(login_url="farmer_login")
def edit_crop(request, crop_id):
    farmer = get_farmer_or_none(request.user)
    if farmer is None:
        return redirect("farmer_login")

    crop = get_object_or_404(
        Crop.objects.select_related("land"), id=crop_id, land__farmer=farmer
    )
    has_investment_activity = InvestmentRequest.objects.filter(
        crop=crop, status__in=["pending", "negotiating", "accepted"]
    ).exists()
    has_sale_activity = (
        CropBid.objects.filter(
            crop=crop, status__in=["awaiting_farmer", "pending", "accepted"]
        ).exists()
        or CropSaleAuction.objects.filter(
            crop=crop, status__in=["awaiting_farmer", "review", "open", "awarded"]
        ).exists()
    )
    if has_investment_activity or has_sale_activity:
        messages.error(
            request,
            "This crop plan cannot be edited while an investor proposal or active/completed sale is linked to it. Finish or close that activity first.",
        )
        return redirect("farmer_dashboard")

    if request.method == "POST":
        form = CropForm(request.POST, instance=crop)
        if form.is_valid():
            form.save()
            messages.success(request, "Your crop plan was updated.")
            return redirect("farmer_dashboard")
    else:
        form = CropForm(instance=crop)

    return render(
        request,
        "core/edit_crop.html",
        {"form": form, "land": crop.land, "crop": crop},
    )


# --------------------------------------------------
# CROP REGISTRATION
# --------------------------------------------------

@login_required
def register_crop(request, land_id):
    farmer = get_farmer_or_none(request.user)

    if farmer is None:
        messages.error(
            request,
            "This account is not linked to a farmer profile.",
        )
        return redirect("farmer_login")

    land = get_object_or_404(Land, id=land_id, farmer=farmer)

    if request.method == "POST":
        form = CropForm(request.POST)

        if form.is_valid():
            crop = form.save(commit=False)
            crop.land = land
            crop.save()

            messages.success(request, "Crop registered successfully.")
            return redirect("farmer_dashboard")
    else:
        form = CropForm()

    return render(
        request,
        "core/register_crop.html",
        {"form": form, "land": land},
    )


# --------------------------------------------------
# FARMER LOGIN
# --------------------------------------------------

def farmer_login(request):
    # Always show the farmer login form, even if another account is
    # currently authenticated. A successful login switches to the
    # account entered in the form.
    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        password = request.POST.get("password", "")

        user = authenticate(
            request,
            username=username,
            password=password,
        )

        farmer = get_farmer_or_none(user) if user else None

        if farmer is None:
            return render(
                request,
                "core/farmer_login.html",
                {
                    "error": (
                        "Invalid credentials or this account is not "
                        "registered as a farmer."
                    )
                },
            )

        login(request, user)
        request.session["farmer_id"] = farmer.id
        return redirect("farmer_dashboard")

    return render(request, "core/farmer_login.html")


# --------------------------------------------------
# FARMER DASHBOARD
# --------------------------------------------------

@login_required
def farmer_dashboard(request):
    farmer = get_farmer_or_none(request.user)

    if farmer is None:
        messages.error(
            request,
            "This account is not linked to a farmer profile.",
        )
        return redirect("farmer_login")

    lands = Land.objects.filter(
        farmer=farmer
    ).prefetch_related("crops")

    crops = Crop.objects.filter(
        land__farmer=farmer
    ).select_related("land")
    insurable_crops = Crop.objects.filter(
        land__farmer=farmer,
        land__land_document__isnull=False,
    ).exclude(land__land_document="").select_related("land")
    add_crop_price_estimates(crops)

    investment_requests = (
        investment_request_queryset()
        .filter(crop__land__farmer=farmer)
        .order_by("-created_at")
    )

    context = {
        "farmer": farmer,
        "lands": lands,
        "crops": crops,
        "investment_requests": investment_requests,
        "total_lands": lands.count(),
        "total_crops": crops.count(),
        "total_investors": (
            investment_requests
            .values("investor_id")
            .distinct()
            .count()
        ),
        "pending_requests": investment_requests.filter(
            status__in=["pending", "negotiating"]
        ).count(),
        "accepted_requests": investment_requests.filter(
            status="accepted"
        ).count(),
        "my_crop_bids": CropBid.objects.filter(farmer=farmer)
        .filter(investor__isnull=True)
        .select_related("requirement", "requirement__buyer", "crop", "crop__land")[:6],
        "joint_bids_to_review": CropBid.objects.filter(
            farmer=farmer, investor__isnull=False, status="awaiting_farmer"
        ).select_related("investor", "crop", "requirement", "requirement__buyer"),
        "joint_bids_active": CropBid.objects.filter(
            farmer=farmer, investor__isnull=False
        ).exclude(status="awaiting_farmer").select_related(
            "investor", "crop", "crop__land", "requirement", "requirement__buyer"
        )[:10],
        "seller_auctions_to_review": CropSaleAuction.objects.filter(
            seller_farmer=farmer,
            seller_investor__isnull=False,
            status="awaiting_farmer",
        ).select_related("crop", "crop__land", "seller_investor"),
        "my_seller_auctions": CropSaleAuction.objects.filter(
            seller_farmer=farmer
        ).select_related("crop", "seller_investor").order_by("-created_at")[:8],
        "notifications": Notification.objects.filter(
            recipient=request.user, is_read=False
        ).order_by("-created_at")[:8],
        "payment_transactions": InvestmentPayment.objects.filter(
            investment_request__crop__land__farmer=farmer
        ).select_related(
            "investment_request__investor", "investment_request__crop"
        ).order_by("-created_at")[:20],
        "insurance_policies": CropInsurancePolicy.objects.filter(
            crop__land__farmer=farmer
        ).select_related("crop", "crop__land").order_by("-created_at"),
        "insurance_form": CropInsurancePolicyForm(
            eligible_crops=insurable_crops
        ),
        "sempulam_insurance_form": SempulamInsuranceApplicationForm(
            eligible_crops=insurable_crops
        ),
        "insurable_crop_count": insurable_crops.count(),
        "sempulam_insurance_applications": SempulamInsuranceApplication.objects.filter(
            farmer=farmer
        ).select_related("crop", "crop__land"),
    }

    return render(
        request,
        "core/farmer_dashboard.html",
        context,
    )


# --------------------------------------------------
# INVESTOR REGISTRATION
# --------------------------------------------------

def investor_register(request):
    # Always allow visitors to open the investor registration page.
    # Registration creates a separate user account and does not redirect
    # to an existing account's dashboard.
    if request.method == "POST":
        form = InvestorForm(request.POST, request.FILES)

        if form.is_valid():
            username = form.cleaned_data["username"]
            password = form.cleaned_data["password"]

            if User.objects.filter(username=username).exists():
                form.add_error("username", "This username is already taken.")
            else:
                with transaction.atomic():
                    user = User.objects.create_user(
                        username=username,
                        password=password,
                        email=form.cleaned_data["email"],
                    )

                    investor = form.save(commit=False)
                    investor.user = user
                    investor.save()

                messages.success(
                    request,
                    "Registration successful. Please log in.",
                )
                return redirect("investor_login")
    else:
        form = InvestorForm()

    return render(
        request,
        "core/investor_register.html",
        {"form": form},
    )


# --------------------------------------------------
# INVESTOR LOGIN
# --------------------------------------------------

def investor_login(request):
    # Always show the investor login form, even if another account is
    # currently authenticated. A successful login switches to the
    # account entered in the form.
    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        password = request.POST.get("password", "")

        user = authenticate(
            request,
            username=username,
            password=password,
        )

        investor = get_investor_or_none(user) if user else None

        if investor is None:
            return render(
                request,
                "core/investor_login.html",
                {
                    "error": (
                        "Invalid credentials or this account is not "
                        "registered as an investor."
                    )
                },
            )

        login(request, user)
        request.session["investor_id"] = investor.id
        return redirect("investor_dashboard")

    return render(request, "core/investor_login.html")


# --------------------------------------------------
# INVESTOR DASHBOARD
# --------------------------------------------------

@login_required
def investor_dashboard(request):
    investor = get_investor_or_none(request.user)

    if investor is None:
        messages.error(
            request,
            "This account is not registered as an investor.",
        )
        return redirect("investor_login")

    investment_requests = (
        investment_request_queryset()
        .filter(investor=investor)
        .prefetch_related("negotiations", "payments")
        .order_by("-created_at")
    )
    joint_crop_bids = CropBid.objects.filter(investor=investor).select_related(
        "crop", "farmer", "requirement", "requirement__buyer"
    ).order_by("-created_at")

    crops = (
        Crop.objects.filter(is_open_for_investment=True)
        .exclude(land__farmer__user=request.user)
        .select_related("land", "land__farmer")
        .order_by("-created_at")
    )
    add_crop_price_estimates(crops)

    context = {
        "investor": investor,
        "crops": crops,
        "investment_requests": investment_requests,
        "joint_crop_bids": joint_crop_bids,
        "my_seller_auctions": CropSaleAuction.objects.filter(
            seller_investor=investor
        ).select_related("crop", "seller_farmer").order_by("-created_at")[:8],
        "payment_form": InvestmentPaymentForm(),
        "payment_transactions": InvestmentPayment.objects.filter(
            investment_request__investor=investor
        ).select_related("investment_request__crop", "investment_request__crop__land")
        .order_by("-created_at")[:20],
        "insurance_policies": CropInsurancePolicy.objects.filter(
            crop__investment_requests__investor=investor,
            crop__investment_requests__status="accepted",
            crop__investment_requests__agreement_confirmed_by_farmer=True,
            crop__investment_requests__agreement_confirmed_by_investor=True,
        ).select_related("crop", "crop__land", "crop__land__farmer").distinct(),
        "my_investments": investment_requests.filter(
            status="accepted"
        ),
        "total_requests": investment_requests.count(),
        "pending_requests": investment_requests.filter(
            status__in=["pending", "negotiating"]
        ).count(),
        "accepted_requests": investment_requests.filter(
            status="accepted"
        ).count(),
        "notifications": Notification.objects.filter(
            recipient=request.user, is_read=False
        ).order_by("-created_at")[:8],
    }

    return render(
        request,
        "core/investor_dashboard.html",
        context,
    )


@login_required(login_url="investor_login")
def submit_investment_payment(request, request_id):
    investor = get_investor_or_none(request.user)
    if investor is None:
        messages.error(request, "Only the investor on this agreement can record a payment.")
        return redirect("investor_login")
    if not require_verified_account(request, investor):
        return redirect("investor_dashboard")
    if request.method != "POST":
        return redirect("investor_dashboard")

    form = InvestmentPaymentForm(request.POST, request.FILES)
    if not form.is_valid():
        messages.error(request, "Check the payment amount, date, and details, then try again.")
        return redirect("investor_dashboard")

    with transaction.atomic():
        agreement = get_object_or_404(
            InvestmentRequest.objects.select_for_update().select_related(
                "crop__land__farmer__user"
            ),
            id=request_id,
            investor=investor,
            status="accepted",
            agreement_confirmed_by_farmer=True,
            agreement_confirmed_by_investor=True,
        )
        agreed_amount = agreement.agreed_investment_amount
        if agreed_amount is None:
            messages.error(request, "This agreement has no confirmed investment amount.")
            return redirect("investor_dashboard")
        recorded_amount = InvestmentPayment.objects.filter(
            investment_request=agreement
        ).exclude(status="rejected").aggregate(total=Sum("amount"))["total"] or Decimal("0")
        if recorded_amount + form.cleaned_data["amount"] > agreed_amount:
            remaining = max(Decimal("0"), agreed_amount - recorded_amount)
            messages.error(request, f"This entry exceeds the remaining agreement amount of INR {remaining}.")
            return redirect("investor_dashboard")
        payment = form.save(commit=False)
        payment.investment_request = agreement
        payment.save()

    notify_user(
        agreement.crop.land.farmer.user,
        "Investor recorded an investment payment",
        f"{investor.name} recorded INR {payment.amount} for {agreement.crop.crop_name}. Please confirm receipt or mark it unconfirmed in your farmer dashboard.",
        agreement,
    )
    messages.success(request, "Payment details recorded. The farmer must confirm receipt.")
    return redirect("investor_dashboard")


@login_required(login_url="farmer_login")
def review_investment_payment(request, payment_id, action):
    farmer = get_farmer_or_none(request.user)
    if farmer is None:
        return redirect("farmer_login")
    if not require_verified_account(request, farmer):
        return redirect("farmer_dashboard")
    if request.method != "POST" or action not in {"confirm", "reject"}:
        return redirect("farmer_dashboard")

    with transaction.atomic():
        payment_reference = get_object_or_404(
            InvestmentPayment.objects.select_related(
                "investment_request__investor__user",
                "investment_request__crop__land__farmer__user",
            ),
            id=payment_id,
            investment_request__crop__land__farmer=farmer,
            status="pending",
        )
        agreement = InvestmentRequest.objects.select_for_update().get(
            id=payment_reference.investment_request_id
        )
        payment = InvestmentPayment.objects.select_for_update().get(
            id=payment_reference.id, status="pending"
        )
        if action == "confirm":
            confirmed_amount = InvestmentPayment.objects.filter(
                investment_request=agreement, status="confirmed"
            ).aggregate(total=Sum("amount"))["total"] or Decimal("0")
            if agreement.agreed_investment_amount is None or confirmed_amount + payment.amount > agreement.agreed_investment_amount:
                messages.error(request, "Confirming this payment would exceed the agreed investment amount.")
                return redirect("farmer_dashboard")
            payment.status = "confirmed"
            title = "Farmer confirmed investment payment"
            message = f"{farmer.name} confirmed receiving INR {payment.amount} for {agreement.crop.crop_name}."
            messages.success(request, "Payment receipt confirmed.")
        else:
            payment.status = "rejected"
            payment.review_note = request.POST.get("review_note", "").strip()[:500]
            title = "Farmer could not confirm investment payment"
            message = f"{farmer.name} marked the INR {payment.amount} entry for {agreement.crop.crop_name} as unconfirmed."
            if payment.review_note:
                message += f" Note: {payment.review_note}"
            messages.info(request, "Payment marked as unconfirmed.")
        payment.reviewed_at = timezone.now()
        payment.save(update_fields=["status", "review_note", "reviewed_at"])

    notify_user(agreement.investor.user, title, message, agreement)
    return redirect("farmer_dashboard")


@login_required(login_url="farmer_login")
def submit_crop_insurance_policy(request):
    farmer = get_farmer_or_none(request.user)
    if farmer is None:
        messages.error(request, "Only a farmer can register insurance for their crop.")
        return redirect("farmer_login")
    if request.method != "POST":
        return redirect("farmer_dashboard")
    eligible_crops = Crop.objects.filter(
        land__farmer=farmer, land__land_document__isnull=False
    ).exclude(land__land_document="")
    form = CropInsurancePolicyForm(
        request.POST, request.FILES, eligible_crops=eligible_crops
    )
    if not form.is_valid():
        messages.error(request, "Check the crop, policy details, amounts, and dates.")
        return redirect("farmer_dashboard")
    policy = form.save(commit=False)
    try:
        policy.save()
    except IntegrityError:
        messages.error(request, "That policy number is already recorded for this crop.")
        return redirect("farmer_dashboard")
    partners = InvestmentRequest.objects.filter(
        crop=policy.crop,
        status="accepted",
        agreement_confirmed_by_farmer=True,
        agreement_confirmed_by_investor=True,
    ).select_related("investor__user")
    for partnership in partners:
        notify_user(
            partnership.investor.user,
            "Crop insurance policy added",
            f"{farmer.name} added a {policy.get_status_display().lower()} insurance policy for {policy.crop.crop_name}. Staff verification is pending.",
            partnership,
        )
    messages.success(request, "Policy recorded. Staff must verify it before it is labelled verified.")
    return redirect("farmer_dashboard")


@login_required(login_url="farmer_login")
@require_POST
def apply_sempulam_crop_insurance(request):
    farmer = get_farmer_or_none(request.user)
    if farmer is None:
        messages.error(request, "Only a farmer can apply for the Sempulam crop plan.")
        return redirect("farmer_login")
    form = SempulamInsuranceApplicationForm(
        request.POST,
        eligible_crops=Crop.objects.filter(
            land__farmer=farmer, land__land_document__isnull=False
        ).exclude(land__land_document=""),
    )
    if not form.is_valid():
        messages.error(request, "Choose one of your registered crops and try again.")
        return redirect("farmer_dashboard")
    application = form.save(commit=False)
    application.farmer = farmer
    application.proposed_premium = Decimal("4000.00")
    application.save()
    messages.success(
        request,
        "Your Sempulam plan application was recorded. The proposed INR 4,000 premium is provisional pending crop and land assessment.",
    )
    return redirect("farmer_dashboard")


@login_required(login_url="farmer_login")
def download_sempulam_insurance_agreement(request, application_id):
    farmer = get_farmer_or_none(request.user)
    if farmer is None:
        messages.error(request, "Only the farmer who applied can access this agreement.")
        return redirect("farmer_login")
    application = get_object_or_404(
        SempulamInsuranceApplication.objects.select_related(
            "farmer", "crop", "crop__land"
        ),
        id=application_id,
        farmer=farmer,
    )
    response = render(
        request,
        "core/sempulam_insurance_agreement.html",
        {"application": application, "farmer": farmer, "land": application.crop.land},
    )
    response["Content-Disposition"] = (
        f'attachment; filename="sempulam-insurance-agreement-{application.id}.html"'
    )
    return response


# --------------------------------------------------
# BUYER MARKETPLACE
# --------------------------------------------------

def validate_auction_price(requirement, price, own_bid=None):
    """Return a buyer-facing error when a competitive auction offer is invalid."""
    if not requirement.open_bidding:
        return None
    now = timezone.now()
    if requirement.bidding_start and requirement.bidding_start > now:
        return f"This auction starts on {timezone.localtime(requirement.bidding_start).strftime('%d %b %Y at %I:%M %p')}."
    if not requirement.bidding_deadline or requirement.bidding_deadline <= now:
        return "The open bidding period has ended."
    if price > requirement.target_price_per_kg:
        return "In open bidding, your offer must be at or below the buyer's target price."
    if own_bid and price >= own_bid.price_per_kg:
        return "Your revised price must be lower than your previous offer."
    leading = CropBid.objects.filter(
        requirement=requirement, status="pending"
    ).exclude(id=getattr(own_bid, "id", None)).order_by("price_per_kg").first()
    if leading and price >= leading.price_per_kg:
        return f"To take the lead, bid below INR {leading.price_per_kg}/kg."
    return None

def buyer_register(request):
    if request.method == "POST":
        form = BuyerRegistrationForm(request.POST, request.FILES)
        if form.is_valid():
            username = form.cleaned_data["username"].strip()
            if User.objects.filter(username=username).exists():
                form.add_error("username", "This username is already taken.")
            else:
                with transaction.atomic():
                    user = User.objects.create_user(
                        username=username,
                        password=form.cleaned_data["password"],
                        email=form.cleaned_data["email"],
                    )
                    buyer = form.save(commit=False)
                    buyer.user = user
                    buyer.save()
                login(request, user)
                return redirect("buyer_dashboard")
    else:
        form = BuyerRegistrationForm()
    return render(request, "core/buyer_register.html", {"form": form})


def buyer_login(request):
    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        password = request.POST.get("password", "")
        user = authenticate(request, username=username, password=password)
        buyer = get_buyer_or_none(user) if user else None
        if buyer is None:
            return render(request, "core/buyer_login.html", {"error": "Invalid credentials or this account is not registered as a buyer."})
        login(request, user)
        return redirect("buyer_dashboard")
    return render(request, "core/buyer_login.html")


@login_required(login_url="buyer_login")
def buyer_dashboard(request):
    buyer = get_buyer_or_none(request.user)
    if buyer is None:
        messages.error(request, "This account is not registered as a buyer.")
        return redirect("buyer_login")

    if request.method == "POST":
        if not require_verified_account(request, buyer):
            return redirect("buyer_dashboard")
        form = BuyerRequirementForm(request.POST)
        if form.is_valid():
            requirement = form.save(commit=False)
            requirement.buyer = buyer
            requirement.save()
            messages.success(request, "Your request was submitted. It will appear in the buyer marketplace after staff review.")
            return redirect("buyer_dashboard")
    else:
        form = BuyerRequirementForm()

    visible_bids = CropBid.objects.exclude(status="awaiting_farmer").select_related(
        "farmer", "investor", "crop"
    )
    requirements = buyer.requirements.prefetch_related(
        Prefetch("bids", queryset=visible_bids)
    ).order_by("-created_at")
    auction_now = timezone.now()
    for requirement in requirements:
        has_auction_bids = requirement.bids.exists()
        requirement.auction_can_reschedule = (
            requirement.status == "open"
            and requirement.open_bidding
            and requirement.bidding_deadline
            and requirement.bidding_deadline > auction_now
        )
        requirement.auction_can_change_start = (
            not has_auction_bids
            or requirement.bidding_start is None
            or requirement.bidding_start > auction_now
        )
    return render(request, "core/buyer_dashboard.html", {
        "buyer": buyer,
        "verification_profile": buyer,
        "form": form,
        "requirements": requirements,
        "open_count": buyer.requirements.filter(status="open").count(),
        "review_count": buyer.requirements.filter(status="review").count(),
        "pending_bids": CropBid.objects.filter(requirement__buyer=buyer, status="pending").count(),
        "notifications": Notification.objects.filter(
            recipient=request.user, is_read=False
        ).order_by("-created_at")[:8],
        "auction_now": auction_now,
    })


def buyer_marketplace(request):
    farmer = get_farmer_or_none(request.user) if request.user.is_authenticated else None
    investor = get_investor_or_none(request.user) if request.user.is_authenticated else None
    requirements = BuyerRequirement.objects.filter(
        status="open", delivery_date__gte=timezone.localdate()
    ).select_related("buyer").order_by("delivery_date", "-created_at")
    if farmer:
        requirements = requirements.annotate(has_bid=Exists(CropBid.objects.filter(
            requirement_id=OuterRef("pk"), farmer=farmer, investor__isnull=True
        )))
    if investor:
        requirements = requirements.annotate(investor_has_bid=Exists(CropBid.objects.filter(
            requirement_id=OuterRef("pk"), investor=investor
        )))
    farmer_crops = []
    if farmer:
        farmer_crops = list(Crop.objects.filter(
            land__farmer=farmer,
        ).select_related("land", "land__farmer"))
    eligible_crops = []
    if investor:
        eligible_crops = list(Crop.objects.filter(
            investment_requests__investor=investor,
            investment_requests__status="accepted",
            investment_requests__agreement_confirmed_by_farmer=True,
            investment_requests__agreement_confirmed_by_investor=True,
        ).select_related("land", "land__farmer").distinct())
    requirements = list(requirements)
    public_bids = list(CropBid.objects.filter(
        requirement__in=requirements, status__in=["pending", "accepted"]
    ).select_related("farmer", "investor", "crop", "crop__land").prefetch_related("revisions").order_by("price_per_kg", "created_at"))
    auction_now = timezone.now()
    for requirement in requirements:
        requirement.auction_started = (
            not requirement.bidding_start or requirement.bidding_start <= auction_now
        )
        requirement.bid_period_open = not requirement.open_bidding or (
            requirement.auction_started
            and requirement.bidding_deadline
            and requirement.bidding_deadline > auction_now
        )
        requirement.public_bids = [bid for bid in public_bids if bid.requirement_id == requirement.id]
        requirement.leading_bid = next(
            (bid for bid in requirement.public_bids if bid.status == "pending"), None
        )
        requirement.my_farmer_bid = next(
            (bid for bid in requirement.public_bids if farmer and bid.farmer_id == farmer.id and bid.investor_id is None),
            None,
        )
        requirement.my_investor_bid = next(
            (bid for bid in requirement.public_bids if investor and bid.investor_id == investor.id),
            None,
        )
        if farmer or investor:
            requirement.farmer_crops = [
                crop for crop in farmer_crops
                if crop.crop_name.casefold() == requirement.crop_name.casefold()
                and crop.expected_harvest_date <= requirement.delivery_date
                and (not requirement.variety or crop.variety.casefold() == requirement.variety.casefold())
            ]
            requirement.joint_crops = [
                crop for crop in eligible_crops
                if crop.crop_name.casefold() == requirement.crop_name.casefold()
                and crop.expected_harvest_date <= requirement.delivery_date
                and (not requirement.variety or crop.variety.casefold() == requirement.variety.casefold())
            ]
    return render(request, "core/buyer_marketplace.html", {
        "buyer_requests": requirements,
        "farmer": farmer,
        "investor": investor,
        "now": timezone.now(),
    })


def auction_room(request, requirement_id):
    if not request.user.is_authenticated:
        return redirect("farmer_login")
    farmer = get_farmer_or_none(request.user)
    investor = get_investor_or_none(request.user)
    buyer = get_buyer_or_none(request.user)
    if not (farmer or investor or buyer):
        return redirect("home")
    requirement = get_object_or_404(
        BuyerRequirement.objects.select_related("buyer"),
        id=requirement_id,
        open_bidding=True,
        status__in=["open", "closed", "filled"],
    )
    if buyer and not (farmer or investor) and requirement.buyer_id != buyer.id:
        return HttpResponseForbidden("This buyer auction room is available to its buyer and signed-in suppliers.")

    now = timezone.now()
    bids = list(
        CropBid.objects.filter(
            requirement=requirement, status__in=["pending", "accepted"]
        ).select_related(
            "farmer", "investor", "crop", "crop__land"
        ).prefetch_related("revisions").order_by("price_per_kg", "created_at")
    )
    requirement.public_bids = bids
    requirement.leading_bid = next((bid for bid in bids if bid.status == "pending"), None)
    requirement.bid_period_open = (
        requirement.status == "open"
        and (not requirement.bidding_start or requirement.bidding_start <= now)
        and requirement.bidding_deadline
        and requirement.bidding_deadline > now
    )
    requirement.auction_started = not requirement.bidding_start or requirement.bidding_start <= now
    requirement.my_farmer_bid = next(
        (bid for bid in bids if farmer and bid.farmer_id == farmer.id and bid.investor_id is None),
        None,
    )
    requirement.my_investor_bid = next(
        (bid for bid in bids if investor and bid.investor_id == investor.id),
        None,
    )
    requirement.has_farmer_bid = bool(
        farmer and CropBid.objects.filter(requirement=requirement, farmer=farmer, investor__isnull=True).exists()
    )
    requirement.has_investor_bid = bool(
        investor and CropBid.objects.filter(requirement=requirement, investor=investor).exists()
    )

    farmer_crops = []
    if farmer:
        farmer_crops = list(Crop.objects.filter(
            land__farmer=farmer,
            crop_name__iexact=requirement.crop_name,
            expected_harvest_date__lte=requirement.delivery_date,
        ).select_related("land", "land__farmer"))
    if requirement.variety:
        farmer_crops = [
            crop for crop in farmer_crops
            if crop.variety.casefold() == requirement.variety.casefold()
        ]

    joint_crops = []
    if investor:
        joint_crops = list(Crop.objects.filter(
            investment_requests__investor=investor,
            investment_requests__status="accepted",
            investment_requests__agreement_confirmed_by_farmer=True,
            investment_requests__agreement_confirmed_by_investor=True,
            crop_name__iexact=requirement.crop_name,
            expected_harvest_date__lte=requirement.delivery_date,
        ).select_related("land", "land__farmer").distinct())
        if requirement.variety:
            joint_crops = [
                crop for crop in joint_crops
                if crop.variety.casefold() == requirement.variety.casefold()
            ]

    return render(request, "core/auction_room.html", {
        "requirement": requirement,
        "farmer": farmer,
        "investor": investor,
        "buyer": buyer,
        "farmer_crops": farmer_crops,
        "joint_crops": joint_crops,
        "now": now,
        "notifications": Notification.objects.filter(
            recipient=request.user, is_read=False
        ).order_by("-created_at")[:8],
    })


@login_required(login_url="farmer_login")
def submit_crop_bid(request, requirement_id):
    farmer = get_farmer_or_none(request.user)
    if farmer is None:
        messages.error(request, "Only a farmer account can submit a crop offer.")
        return redirect("farmer_login")
    if not require_verified_account(request, farmer):
        return redirect("buyer_marketplace")
    requirement = get_object_or_404(
        BuyerRequirement,
        id=requirement_id,
        status="open",
        delivery_date__gte=timezone.localdate(),
    )
    if _auction_voice_turn_held_by_other(requirement, request.user):
        messages.error(request, "Another bidder currently has the voice turn. Wait for them to submit or for their turn to expire.")
        return redirect("auction_room", requirement_id=requirement.id)
    if request.method != "POST":
        return redirect(buyer_request_url(requirement))
    if CropBid.objects.filter(requirement=requirement, farmer=farmer, investor__isnull=True).exists():
        messages.info(request, "You have already sent an offer for this request.")
        return redirect(buyer_request_url(requirement))
    eligible_crops = Crop.objects.filter(
        land__farmer=farmer,
        crop_name__iexact=requirement.crop_name,
        expected_harvest_date__lte=requirement.delivery_date,
    ).select_related("land", "land__farmer")
    if requirement.variety:
        eligible_crops = eligible_crops.filter(variety__iexact=requirement.variety)
    form = CropBidForm(
        request.POST, requirement=requirement, eligible_crops=eligible_crops
    )
    if not form.is_valid():
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, error)
        return redirect(buyer_request_url(requirement))
    auction_error = validate_auction_price(requirement, form.cleaned_data["price_per_kg"])
    if auction_error:
        messages.error(request, auction_error)
        return redirect(buyer_request_url(requirement))
    bid = form.save(commit=False)
    bid.requirement = requirement
    bid.farmer = farmer
    bid.crop = form.cleaned_data["crop"]
    try:
        with transaction.atomic():
            requirement = BuyerRequirement.objects.select_for_update().get(id=requirement.id)
            if _auction_voice_turn_held_by_other(requirement, request.user):
                messages.error(request, "Another bidder currently has the voice turn. Wait for them to submit or for their turn to expire.")
                return redirect("auction_room", requirement_id=requirement.id)
            bid.requirement = requirement
            bid.save()
            if requirement.open_bidding:
                CropBidRevision.objects.create(
                    bid=bid, quantity_kg=bid.quantity_kg,
                    price_per_kg=bid.price_per_kg, message=bid.message,
                )
            _release_auction_voice_turn(requirement, request.user)
    except IntegrityError:
        messages.info(request, "You have already sent an offer for this request.")
        return redirect(buyer_request_url(requirement))
    new_offer_notification = notify_user(
        requirement.buyer.user,
        "New farmer offer",
        f"{farmer.name} offered {bid.quantity_kg} kg of {requirement.crop_name} at ₹{bid.price_per_kg}/kg.",
    )
    if new_offer_notification and requirement.open_bidding:
        new_offer_notification.target_url = reverse("auction_room", args=[requirement.id])
        new_offer_notification.save(update_fields=["target_url"])
    messages.success(request, "Your offer has been sent to the buyer.")
    return redirect(buyer_request_url(requirement))


@login_required(login_url="investor_login")
def submit_joint_crop_bid(request, requirement_id):
    investor = get_investor_or_none(request.user)
    if investor is None:
        messages.error(request, "Only a registered investor can make a joint crop offer.")
        return redirect("investor_login")
    if not require_verified_account(request, investor):
        return redirect("buyer_marketplace")
    if request.method != "POST":
        return redirect("buyer_marketplace")
    requirement = get_object_or_404(
        BuyerRequirement, id=requirement_id, status="open",
        delivery_date__gte=timezone.localdate(),
    )
    if _auction_voice_turn_held_by_other(requirement, request.user):
        messages.error(request, "Another bidder currently has the voice turn. Wait for them to submit or for their turn to expire.")
        return redirect("auction_room", requirement_id=requirement.id)
    eligible_crops = Crop.objects.filter(
        investment_requests__investor=investor,
        investment_requests__status="accepted",
        investment_requests__agreement_confirmed_by_farmer=True,
        investment_requests__agreement_confirmed_by_investor=True,
        crop_name__iexact=requirement.crop_name,
        expected_harvest_date__lte=requirement.delivery_date,
    ).select_related("land", "land__farmer").distinct()
    if requirement.variety:
        eligible_crops = eligible_crops.filter(variety__iexact=requirement.variety)
    form = JointCropBidForm(
        request.POST, eligible_crops=eligible_crops, requirement=requirement
    )
    if not form.is_valid():
        messages.error(request, "Choose a crop from a confirmed farmer partnership and check the quantity and price.")
        return redirect(buyer_request_url(requirement))
    if CropBid.objects.filter(requirement=requirement, investor=investor).exists():
        messages.info(request, "You have already made a joint offer for this request.")
        return redirect(buyer_request_url(requirement))
    crop = form.cleaned_data["crop"]
    auction_error = validate_auction_price(requirement, form.cleaned_data["price_per_kg"])
    if auction_error:
        messages.error(request, auction_error)
        return redirect(buyer_request_url(requirement))
    with transaction.atomic():
        requirement = BuyerRequirement.objects.select_for_update().get(id=requirement.id)
        if _auction_voice_turn_held_by_other(requirement, request.user):
            messages.error(request, "Another bidder currently has the voice turn. Wait for them to submit or for their turn to expire.")
            return redirect("auction_room", requirement_id=requirement.id)
        bid = CropBid.objects.create(
            requirement=requirement,
            farmer=crop.land.farmer,
            investor=investor,
            crop=crop,
            quantity_kg=form.cleaned_data["quantity_kg"],
            price_per_kg=form.cleaned_data["price_per_kg"],
            message=form.cleaned_data["message"],
            status="awaiting_farmer",
        )
        _release_auction_voice_turn(requirement, request.user)
    notify_user(
        crop.land.farmer.user,
        "Investor proposed a joint crop sale",
        f"{investor.name} proposed offering your {crop.crop_name} crop to {requirement.buyer.business_name or requirement.buyer.name}. Approve or decline it from your farmer dashboard.",
        target_url=reverse("farmer_dashboard") + "#joint-bids-to-review",
    )
    messages.success(request, "Your joint offer was sent to the farmer for approval before the buyer can see it.")
    return redirect(buyer_request_url(requirement))


@login_required(login_url="farmer_login")
def review_joint_crop_bid(request, bid_id, action):
    farmer = get_farmer_or_none(request.user)
    if farmer is None:
        return redirect("farmer_login")
    if not require_verified_account(request, farmer):
        return redirect("farmer_dashboard")
    if request.method != "POST" or action not in {"approve", "decline"}:
        return redirect("farmer_dashboard")
    bid = get_object_or_404(
        CropBid.objects.select_related("investor__user", "requirement__buyer"),
        id=bid_id, farmer=farmer, status="awaiting_farmer",
        requirement__status="open",
    )
    if action == "approve":
        auction_error = validate_auction_price(bid.requirement, bid.price_per_kg)
        if auction_error:
            messages.error(request, f"This joint offer cannot enter the auction yet: {auction_error}")
            return redirect("farmer_dashboard")
        bid.status = "pending"
        bid.save(update_fields=["status"])
        if bid.requirement.open_bidding:
            CropBidRevision.objects.create(
                bid=bid, quantity_kg=bid.quantity_kg,
                price_per_kg=bid.price_per_kg, message=bid.message,
            )
        notify_user(
            bid.requirement.buyer.user,
            "New joint farmer-investor offer",
            f"{farmer.name} and investor {bid.investor.name} jointly offered {bid.quantity_kg} kg of {bid.requirement.crop_name} at INR {bid.price_per_kg}/kg.",
            target_url=reverse("auction_room", args=[bid.requirement_id]) if bid.requirement.open_bidding else "",
        )
        notify_user(
            bid.investor.user,
            "Farmer approved your joint offer",
            "Your joint crop offer is now visible to the buyer.",
            target_url=reverse("auction_room", args=[bid.requirement_id]) if bid.requirement.open_bidding else "",
        )
        messages.success(request, "Joint offer approved and sent to the buyer.")
    else:
        bid.status = "declined"
        bid.save(update_fields=["status"])
        notify_user(bid.investor.user, "Farmer declined your joint offer", "The farmer declined this crop offer. It was not sent to the buyer.")
        messages.info(request, "Joint offer declined; the buyer will not see it.")
    return redirect("farmer_dashboard")


@require_POST
def revise_open_crop_bid(request, bid_id):
    if not request.user.is_authenticated:
        messages.info(request, "Sign in as a farmer or investor to join the open bidding.")
        return redirect("buyer_marketplace")
    bid = get_object_or_404(
        CropBid.objects.select_related("requirement", "farmer", "investor", "crop"),
        id=bid_id,
    )
    farmer = get_farmer_or_none(request.user)
    investor = get_investor_or_none(request.user)
    is_owner = (
        (bid.investor_id is None and farmer and bid.farmer_id == farmer.id)
        or (bid.investor_id and investor and bid.investor_id == investor.id)
    )
    if not is_owner:
        messages.error(request, "Only the farmer or investor who made this offer can revise it.")
        return redirect("buyer_marketplace")
    if not require_verified_account(request, farmer or investor):
        return redirect("buyer_marketplace")
    requirement = bid.requirement
    if _auction_voice_turn_held_by_other(requirement, request.user):
        messages.error(request, "Another bidder currently has the voice turn. Wait for them to submit or for their turn to expire.")
        return redirect("auction_room", requirement_id=requirement.id)
    if not requirement.open_bidding or bid.status != "pending":
        messages.info(request, "Only an active offer in an open auction can be revised.")
        return redirect("buyer_marketplace")
    form = CropAuctionRevisionForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Enter a valid quantity and price for your revised offer.")
        return redirect("buyer_marketplace")
    quantity = form.cleaned_data["quantity_kg"]
    price = form.cleaned_data["price_per_kg"]
    if quantity > requirement.quantity_kg or (bid.crop_id and quantity > bid.crop.expected_quantity * 100):
        messages.error(request, "The revised quantity exceeds the buyer request or recorded harvest.")
        return redirect("buyer_marketplace")
    auction_error = validate_auction_price(requirement, price, own_bid=bid)
    if auction_error:
        messages.error(request, auction_error)
        return redirect("buyer_marketplace")
    with transaction.atomic():
        requirement = BuyerRequirement.objects.select_for_update().get(id=requirement.id)
        if _auction_voice_turn_held_by_other(requirement, request.user):
            messages.error(request, "Another bidder currently has the voice turn. Wait for them to submit or for their turn to expire.")
            return redirect("auction_room", requirement_id=requirement.id)
        bid.quantity_kg = quantity
        bid.price_per_kg = price
        bid.message = form.cleaned_data["message"]
        bid.save(update_fields=["quantity_kg", "price_per_kg", "message"])
        _release_auction_voice_turn(requirement, request.user)
        CropBidRevision.objects.create(
            bid=bid, quantity_kg=quantity, price_per_kg=price, message=bid.message
        )
    messages.success(request, "Your lower auction offer is now visible to participating farmers and investors.")
    return redirect("buyer_marketplace")


@login_required(login_url="buyer_login")
def update_crop_bid(request, bid_id, action):
    buyer = get_buyer_or_none(request.user)
    if buyer is None:
        messages.error(request, "Only the buyer who posted this request can manage its offers.")
        return redirect("buyer_login")
    if not require_verified_account(request, buyer):
        return redirect("buyer_dashboard")
    if request.method != "POST" or action not in {"accept", "decline"}:
        return redirect("buyer_dashboard")

    with transaction.atomic():
        bid = get_object_or_404(
            CropBid.objects.select_for_update().select_related(
                "requirement", "farmer__user", "investor__user"
            ),
            id=bid_id,
            requirement__buyer=buyer,
        )
        requirement = BuyerRequirement.objects.select_for_update().get(id=bid.requirement_id)
        if bid.status != "pending" or (action == "accept" and requirement.status != "open"):
            messages.info(request, "This offer can no longer be changed.")
            return redirect("buyer_dashboard")
        if action == "accept":
            already_accepted = CropBid.objects.filter(
                requirement=requirement, status="accepted"
            ).aggregate(total=Sum("quantity_kg"))["total"] or Decimal("0")
            if already_accepted + bid.quantity_kg > requirement.quantity_kg:
                messages.error(request, "Accepting this offer would exceed the requested quantity. Close or adjust the request first.")
                return redirect("buyer_dashboard")
            bid.status = "accepted"
            bid.accepted_at = timezone.now()
            bid.save(update_fields=["status", "accepted_at"])
            if already_accepted + bid.quantity_kg == requirement.quantity_kg:
                requirement.status = "filled"
                requirement.save(update_fields=["status"])
            notice = (
                f"Your offer for {requirement.crop_name} was accepted at "
                f"INR {bid.price_per_kg}/kg for {bid.quantity_kg} kg. "
                "Open the sale agreement for the accepted terms and acceptance time."
            )
            messages.success(request, "Offer accepted.")
        else:
            bid.status = "declined"
            bid.save(update_fields=["status"])
            notice = f"Your offer for {requirement.crop_name} was declined."
            messages.success(request, "Offer declined.")
    agreement_url = reverse("crop_sale_agreement", kwargs={"bid_id": bid.id}) if action == "accept" else ""
    if action == "accept":
        accepted_title = (
            "Auction offer accepted — sale agreement ready"
            if bid.requirement.open_bidding
            else "Crop offer accepted — sale agreement ready"
        )
        notify_user(
            bid.farmer.user, accepted_title, notice, target_url=agreement_url
        )
        notify_user(
            buyer.user, accepted_title, notice, target_url=agreement_url
        )
    else:
        notify_user(bid.farmer.user, "Buyer updated your offer", notice)
    if bid.investor_id:
        if action == "accept":
            notify_user(
                bid.investor.user, accepted_title, notice, target_url=agreement_url
            )
        else:
            notify_user(bid.investor.user, "Buyer updated your joint offer", notice)
    return redirect("buyer_dashboard")


@login_required
def crop_sale_agreement(request, bid_id):
    bid = get_object_or_404(
        CropBid.objects.select_related(
            "requirement__buyer__user",
            "farmer__user",
            "investor__user",
            "crop__land",
        ),
        id=bid_id,
        status="accepted",
    )
    buyer = get_buyer_or_none(request.user)
    farmer = get_farmer_or_none(request.user)
    investor = get_investor_or_none(request.user)
    is_party = (
        (buyer and bid.requirement.buyer_id == buyer.id)
        or (farmer and bid.farmer_id == farmer.id)
        or (investor and bid.investor_id == investor.id)
    )
    if not is_party:
        return HttpResponseForbidden("This sale agreement is available only to its buyer and suppliers.")
    dashboard_url = (
        reverse("farmer_dashboard") if farmer
        else reverse("investor_dashboard") if investor
        else reverse("buyer_dashboard")
    )
    return render(request, "core/crop_sale_agreement.html", {
        "bid": bid,
        "requirement": bid.requirement,
        "buyer": bid.requirement.buyer,
        "farmer": bid.farmer,
        "investor": bid.investor,
        "total_value": bid.quantity_kg * bid.price_per_kg,
        "accepted_at": bid.accepted_at,
        "dashboard_url": dashboard_url,
    })


@login_required(login_url="buyer_login")
def close_buyer_requirement(request, requirement_id):
    buyer = get_buyer_or_none(request.user)
    if buyer is None:
        return redirect("buyer_login")
    if not require_verified_account(request, buyer):
        return redirect("buyer_dashboard")
    if request.method == "POST":
        requirement = get_object_or_404(
            BuyerRequirement,
            id=requirement_id,
            buyer=buyer,
            status__in=["review", "open"],
        )
        requirement.status = "closed"
        requirement.save(update_fields=["status"])
        messages.success(request, "Your crop request is closed; farmers can no longer send offers.")
    return redirect("buyer_dashboard")


@login_required(login_url="buyer_login")
@require_POST
def reschedule_buyer_auction(request, requirement_id):
    buyer = get_buyer_or_none(request.user)
    if buyer is None:
        return redirect("buyer_login")
    if not require_verified_account(request, buyer):
        return redirect("buyer_dashboard")
    requirement = get_object_or_404(
        BuyerRequirement,
        id=requirement_id,
        buyer=buyer,
        status="open",
        open_bidding=True,
    )
    now = timezone.now()
    if not requirement.bidding_deadline or requirement.bidding_deadline <= now:
        messages.error(request, "This auction has ended and can no longer be rescheduled.")
        return redirect("buyer_dashboard")

    form = BuyerAuctionScheduleForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Enter valid auction date and time values.")
        return redirect("buyer_dashboard")

    new_deadline = form.cleaned_data["bidding_deadline"]
    has_auction_bids = requirement.bids.exists()
    can_change_start = (
        not has_auction_bids
        or (
            requirement.bidding_start is not None
            and requirement.bidding_start > now
        )
    )
    if can_change_start:
        new_start = form.cleaned_data["bidding_start"]
        if not new_start or new_start <= now:
            messages.error(request, "Choose a future start time for this auction.")
            return redirect("buyer_dashboard")
        if new_deadline <= new_start:
            messages.error(request, "The closing time must be later than the new start time.")
            return redirect("buyer_dashboard")
        requirement.bidding_start = new_start
    elif new_deadline <= requirement.bidding_deadline:
        messages.error(request, "While bidding is live, you can only extend the closing time.")
        return redirect("buyer_dashboard")

    if new_deadline <= now:
        messages.error(request, "Choose a closing time in the future.")
        return redirect("buyer_dashboard")

    requirement.bidding_deadline = new_deadline
    requirement.save(update_fields=["bidding_start", "bidding_deadline"])
    start_text = timezone.localtime(requirement.bidding_start).strftime("%d %b %Y at %I:%M %p IST")
    deadline_text = timezone.localtime(new_deadline).strftime("%d %b %Y at %I:%M %p IST")
    notice = (
        f"The {requirement.crop_name} auction schedule changed. "
        f"Bidding starts {start_text} and closes {deadline_text}. "
        "Visit Buyer requests to view the auction."
    )
    supplier_users = User.objects.filter(is_active=True).filter(
        Q(farmer__isnull=False) | Q(investor__isnull=False)
    ).distinct()
    Notification.objects.bulk_create([
        Notification(
            recipient=user,
            title=f"{requirement.crop_name} auction time changed"[:150],
            message=notice,
            target_url=reverse("auction_room", args=[requirement.id]),
        )
        for user in supplier_users.iterator()
    ])
    messages.success(request, "Auction schedule updated. Signed-in farmers and investors have been notified.")
    return redirect("buyer_dashboard")


# --------------------------------------------------
# STAFF BUYER-REQUEST REVIEW PORTAL
# --------------------------------------------------

def staff_portal_login(request):
    if (
        request.user.is_authenticated
        and request.user.is_staff
        and request.session.get("staff_portal_authenticated")
    ):
        return redirect("staff_portal")
    error = None
    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        password = request.POST.get("password", "")
        user = authenticate(request, username=username, password=password)
        if user is not None and user.is_staff:
            login(request, user)
            request.session["staff_portal_authenticated"] = True
            return redirect("staff_portal")
        error = "Those sign-in details do not have staff access."
    return render(request, "core/staff_portal_login.html", {"error": error})


@staff_portal_required
def staff_portal(request):
    verification_queue = account_verification_queue()
    pending_requirements = BuyerRequirement.objects.filter(status="review").select_related(
        "buyer", "buyer__user"
    ).prefetch_related("bids")
    pending_insurance_policies = CropInsurancePolicy.objects.filter(
        status="pending"
    ).select_related("crop", "crop__land", "crop__land__farmer")
    pending_sale_auctions = CropSaleAuction.objects.filter(status="review").select_related(
        "crop", "crop__land", "seller_farmer", "seller_investor"
    )
    return render(request, "core/staff_portal.html", {
        "account_verification_queue": verification_queue,
        "account_verification_count": sum(
            1 for profile in verification_queue
            if profile.verification_status == "pending"
        ),
        "pending_requirements": pending_requirements,
        "pending_sale_auctions": pending_sale_auctions,
        "pending_sale_auction_count": pending_sale_auctions.count(),
        "pending_insurance_policies": pending_insurance_policies,
        "pending_count": pending_requirements.count(),
        "pending_insurance_count": pending_insurance_policies.count(),
        "open_count": BuyerRequirement.objects.filter(status="open").count(),
        "closed_count": BuyerRequirement.objects.filter(status="closed").count(),
    })


@staff_portal_required
def staff_account_document(request, role, profile_id):
    role_model = {"farmer": Farmer, "investor": Investor, "buyer": BuyerProfile}.get(role)
    if role_model is None:
        return HttpResponseForbidden("Invalid account role.")
    profile = get_object_or_404(role_model, id=profile_id)
    document = (
        profile.aadhaar_image if role == "farmer" else
        profile.identity_document
    )
    if not document:
        return HttpResponseForbidden("No identity document was submitted.")
    response = FileResponse(document.open("rb"), as_attachment=True, filename=Path(document.name).name)
    response["X-Content-Type-Options"] = "nosniff"
    return response


@require_POST
@staff_portal_required
def review_account_verification(request, role, profile_id, action):
    role_model = {"farmer": Farmer, "investor": Investor, "buyer": BuyerProfile}.get(role)
    if role_model is None or action not in {"verify", "needs-update"}:
        messages.error(request, "Unknown account review action.")
        return redirect("staff_portal")
    profile = get_object_or_404(role_model, id=profile_id)
    note = request.POST.get("verification_note", "").strip()[:500]
    has_document = bool(profile.aadhaar_image) if role == "farmer" else bool(profile.identity_document)
    if action == "verify" and not has_document:
        messages.error(request, "This account has no uploaded identity document to review.")
        return redirect("staff_portal")
    if action == "needs-update" and not note:
        messages.error(request, "Add a short note explaining what document needs correction.")
        return redirect("staff_portal")
    profile.verification_status = "verified" if action == "verify" else "needs_update"
    profile.verification_note = note
    profile.verification_reviewed_at = timezone.now()
    profile.verification_reviewed_by = request.user
    profile.save(update_fields=[
        "verification_status", "verification_note", "verification_reviewed_at", "verification_reviewed_by"
    ])
    if profile.user_id:
        if action == "verify":
            title, body = "Account identity verified", "Staff reviewed your submitted identity document. Your account is verified."
        else:
            title, body = "Identity document needs an update", f"Please sign in and submit an updated document. Staff note: {note}"
        notify_user(profile.user, title, body, target_url=reverse("account_verification_update"))
    messages.success(request, f"{profile.name} account marked {'verified' if action == 'verify' else 'for document update'}.")
    return redirect("staff_portal")


@login_required
def account_verification_update(request):
    profile = get_account_verification_profile(request.user)
    if profile is None:
        messages.error(request, "No farmer, investor, or buyer profile is linked to this account.")
        return redirect("home")
    if profile.verification_status != "needs_update":
        return redirect({Farmer: "farmer_dashboard", Investor: "investor_dashboard", BuyerProfile: "buyer_dashboard"}[type(profile)])
    if isinstance(profile, Farmer):
        form_class = FarmerVerificationResubmissionForm
    elif isinstance(profile, Investor):
        form_class = InvestorVerificationResubmissionForm
    else:
        form_class = BuyerVerificationResubmissionForm
    form = form_class(request.POST or None, request.FILES or None, instance=profile)
    if request.method == "POST" and form.is_valid():
        profile = form.save(commit=False)
        profile.verification_status = "pending"
        profile.verification_note = ""
        profile.verification_reviewed_at = None
        profile.verification_reviewed_by = None
        profile.save()
        messages.success(request, "Your updated document was submitted for staff review.")
        return redirect({Farmer: "farmer_dashboard", Investor: "investor_dashboard", BuyerProfile: "buyer_dashboard"}[type(profile)])
    return render(request, "core/account_verification_update.html", {"profile": profile, "form": form})


@require_POST
@staff_portal_required
def review_seller_auction(request, auction_id, action):
    if action not in {"approve", "reject"}:
        messages.error(request, "Unknown auction review action.")
        return redirect("staff_portal")
    auction = get_object_or_404(
        CropSaleAuction.objects.select_related(
            "crop", "seller_farmer__user", "seller_investor__user"
        ),
        id=auction_id,
        status="review",
    )
    if action == "approve":
        if auction.bidding_deadline <= timezone.now():
            messages.error(request, "The auction closing time has passed. Ask the seller to create a new schedule.")
            return redirect("staff_portal")
        auction.status = "open"
        auction.approved_at = timezone.now()
        auction.save(update_fields=["status", "approved_at"])
        room_url = reverse("seller_auction_room", args=[auction.id])
        start_text = timezone.localtime(auction.bidding_start).strftime("%d %b at %I:%M %p IST")
        end_text = timezone.localtime(auction.bidding_deadline).strftime("%d %b at %I:%M %p IST")
        notice = (
            f"{auction.crop.crop_name} is listed for ascending bids from "
            f"INR {auction.starting_price_per_kg}/kg. Starts {start_text}, "
            f"closes {end_text}. Open the auction room to bid."
        )
        buyers = User.objects.filter(is_active=True, buyerprofile__isnull=False).distinct()
        Notification.objects.bulk_create([
            Notification(
                recipient=user,
                title=f"New {auction.crop.crop_name} crop auction",
                message=notice,
                target_url=room_url,
            )
            for user in buyers.iterator()
        ])
        notify_user(
            auction.seller_farmer.user,
            "Your crop auction is published",
            notice,
            target_url=room_url,
        )
        if auction.seller_investor_id:
            notify_user(
                auction.seller_investor.user,
                "Your joint crop auction is published",
                notice,
                target_url=room_url,
            )
        messages.success(request, f"The {auction.crop.crop_name} crop auction is now published.")
    else:
        auction.status = "rejected"
        auction.save(update_fields=["status"])
        notice = f"Staff did not approve the crop auction for {auction.crop.crop_name}."
        notify_user(auction.seller_farmer.user, "Crop auction not approved", notice, target_url=reverse("seller_auction_marketplace"))
        if auction.seller_investor_id:
            notify_user(auction.seller_investor.user, "Crop auction not approved", notice, target_url=reverse("seller_auction_marketplace"))
        messages.info(request, "The crop auction was rejected.")
    return redirect("staff_portal")


@require_POST
@staff_portal_required
def review_buyer_requirement(request, requirement_id, action):
    requirement = get_object_or_404(BuyerRequirement, id=requirement_id, status="review")
    if action == "approve":
        requirement.status = "open"
        requirement.save(update_fields=["status"])
        if requirement.open_bidding and requirement.bidding_start and requirement.bidding_deadline:
            start_time = timezone.localtime(requirement.bidding_start).strftime("%d %b %Y at %I:%M %p")
            close_time = timezone.localtime(requirement.bidding_deadline).strftime("%d %b %Y at %I:%M %p")
            title = f"Upcoming {requirement.crop_name} auction"
            variety_label = f" ({requirement.variety})" if requirement.variety else ""
            notice = (
                f"An open auction for {requirement.crop_name}"
                f"{variety_label} is scheduled to start {start_time} "
                f"and close {close_time}. Need: {requirement.quantity_kg} kg in {requirement.delivery_location}. "
                "Sign in to the buyer marketplace to follow the public offers."
            )
            stakeholder_users = User.objects.filter(is_active=True).filter(
                Q(farmer__isnull=False)
                | Q(investor__isnull=False)
                | Q(buyerprofile=requirement.buyer)
            ).distinct()
            Notification.objects.bulk_create([
                Notification(recipient=user, title=title[:150], message=notice, target_url=reverse("auction_room", args=[requirement.id]))
                for user in stakeholder_users.iterator()
            ])
        messages.success(request, f"The {requirement.crop_name} request is now published in the buyer marketplace.")
    elif action == "reject":
        requirement.status = "closed"
        requirement.save(update_fields=["status"])
        messages.success(request, "The request was declined and will not be shown to farmers.")
    else:
        messages.error(request, "Unknown review action.")
    return redirect("staff_portal")


def mark_notification_read(request, notification_id):
    if not request.user.is_authenticated:
        return redirect("home")
    notification = get_object_or_404(
        Notification, id=notification_id, recipient=request.user
    )
    if request.method not in {"GET", "POST"}:
        return redirect("home")
    if not notification.is_read:
        notification.is_read = True
        notification.save(update_fields=["is_read"])
    if request.method == "GET" and notification.target_url.startswith("/") and not notification.target_url.startswith("//"):
        return redirect(notification.target_url)
    if get_farmer_or_none(request.user):
        return redirect("farmer_dashboard")
    if get_investor_or_none(request.user):
        return redirect("investor_dashboard")
    if get_buyer_or_none(request.user):
        return redirect("buyer_dashboard")
    return redirect("home")


@require_POST
@staff_portal_required
def review_crop_insurance_policy(request, policy_id, action):
    policy = get_object_or_404(
        CropInsurancePolicy.objects.select_related("crop", "crop__land__farmer"),
        id=policy_id,
        status="pending",
    )
    if action == "verify":
        policy.status = "verified"
        policy.verified_at = timezone.now()
        message = f"Staff verified the submitted insurance details for {policy.crop.crop_name}."
        messages.success(request, "Insurance policy marked verified.")
    elif action == "reject":
        policy.status = "rejected"
        policy.verified_at = None
        message = f"Staff could not verify the insurance details for {policy.crop.crop_name}."
        messages.info(request, "Insurance policy marked unverified.")
    else:
        messages.error(request, "Unknown insurance review action.")
        return redirect("staff_portal")
    policy.verification_note = request.POST.get("verification_note", "").strip()[:500]
    policy.save(update_fields=["status", "verified_at", "verification_note"])
    notify_user(
        policy.crop.land.farmer.user,
        "Crop insurance review updated",
        message + (f" Note: {policy.verification_note}" if policy.verification_note else ""),
    )
    partnerships = InvestmentRequest.objects.filter(
        crop=policy.crop,
        status="accepted",
        agreement_confirmed_by_farmer=True,
        agreement_confirmed_by_investor=True,
    ).select_related("investor__user")
    for partnership in partnerships:
        notify_user(
            partnership.investor.user,
            "Crop insurance review updated",
            message + (f" Note: {policy.verification_note}" if policy.verification_note else ""),
            partnership,
        )
    return redirect("staff_portal")


# --------------------------------------------------
# INVESTMENT OPPORTUNITY DETAILS
# --------------------------------------------------

def investment_opportunity(request, crop_id):
    crop = get_object_or_404(
        Crop.objects.select_related(
            "land",
            "land__farmer",
        ),
        id=crop_id,
        is_open_for_investment=True,
    )
    add_crop_price_estimates([crop])

    investor = None
    existing_request = None

    if request.user.is_authenticated:
        investor = get_investor_or_none(request.user)

        if investor:
            existing_request = InvestmentRequest.objects.filter(
                investor=investor,
                crop=crop,
            ).order_by("-created_at").first()

    return render(
        request,
        "core/investment_opportunity.html",
        {
            "crop": crop,
            "investor": investor,
            "existing_request": existing_request,
        },
    )


# --------------------------------------------------
# INVESTOR SENDS AN INVESTMENT REQUEST
# --------------------------------------------------

@login_required
def send_investment_request(request, crop_id):
    if request.method != "POST":
        return redirect("investor_dashboard")

    investor = get_investor_or_none(request.user)

    if investor is None:
        messages.error(
            request,
            "Only registered investors can submit requests.",
        )
        return redirect("investor_login")

    if not require_verified_account(request, investor):
        return redirect("investment_opportunity", crop_id=crop_id)

    crop = get_object_or_404(
        Crop.objects.select_related(
            "land",
            "land__farmer",
            "land__farmer__user",
        ),
        id=crop_id,
        is_open_for_investment=True,
    )

    if crop.land.farmer.user_id == request.user.id:
        messages.error(request, "You cannot invest in your own crop.")
        return redirect("investment_opportunity", crop_id=crop.id)

    if InvestmentRequest.objects.filter(
        investor=investor,
        crop=crop,
        status__in=["pending", "negotiating", "accepted"],
    ).exists():
        messages.info(
            request,
            "You already have an active request for this crop.",
        )
        return redirect("investor_dashboard")

    amount_value = request.POST.get(
        "investment_amount", ""
    ).strip()

    investor_share_value = request.POST.get(
        "requested_investor_share",
        str(crop.investor_profit_share),
    ).strip()

    farmer_share_value = request.POST.get(
        "requested_farmer_share", ""
    ).strip()

    requirements = request.POST.get(
        "investor_requirements", ""
    ).strip()
    selected_requirements = []
    if request.POST.get("site_inspection_required") == "yes":
        selected_requirements.append("Site inspection requested")
    if request.POST.get("profit_sharing_details_required") == "yes":
        selected_requirements.append("Additional profit-sharing details requested")
    if requirements:
        selected_requirements.append(requirements)
    requirements = "\n".join(selected_requirements)

    message = request.POST.get("message", "").strip()

    if not valid_amount(amount_value):
        messages.error(
            request,
            "Enter a valid investment amount greater than zero.",
        )
        return redirect("investment_opportunity", crop_id=crop.id)

    if not valid_percentage(investor_share_value):
        messages.error(
            request,
            "Enter a valid investor profit share from 0 to 100.",
        )
        return redirect("investment_opportunity", crop_id=crop.id)

    investor_share = Decimal(investor_share_value)

    if not farmer_share_value:
        farmer_share = Decimal("100") - investor_share
    elif valid_percentage(farmer_share_value):
        farmer_share = Decimal(farmer_share_value)
    else:
        messages.error(
            request,
            "Enter a valid farmer profit share from 0 to 100.",
        )
        return redirect("investment_opportunity", crop_id=crop.id)

    if not shares_add_to_100(farmer_share, investor_share):
        messages.error(
            request,
            "Farmer and investor profit shares must total 100%.",
        )
        return redirect("investment_opportunity", crop_id=crop.id)

    amount = Decimal(amount_value)

    with transaction.atomic():
        investment_request = InvestmentRequest.objects.create(
            investor=investor,
            crop=crop,
            investment_amount=amount,
            requested_investor_share=investor_share,
            requested_farmer_share=farmer_share,
            investor_requirements=requirements,
            message=message,
            status="pending",
        )

        InvestmentNegotiation.objects.create(
            investment_request=investment_request,
            offered_by="investor",
            investment_amount=amount,
            investor_profit_share=investor_share,
            farmer_profit_share=farmer_share,
            requirements=requirements,
            message=message,
        )

        farmer = crop.land.farmer

        notify_user(
            farmer.user,
            "New investment request",
            (
                f"{investor.name} proposed an investment of "
                f"₹{amount} for {crop.crop_name}, requesting "
                f"{investor_share}% of the net profit. "
                "Review the proposal in Sempulam."
            ),
            investment_request,
        )

    messages.success(
        request,
        "Your investment proposal has been sent to the farmer.",
    )
    return redirect("investor_dashboard")


# --------------------------------------------------
# FARMER VIEWS INVESTMENT REQUESTS
# --------------------------------------------------

@login_required
def farmer_investment_requests(request):
    farmer = get_farmer_or_none(request.user)

    if farmer is None:
        messages.error(
            request,
            "This account is not linked to a farmer profile.",
        )
        return redirect("farmer_login")

    investment_requests = (
        investment_request_queryset()
        .filter(crop__land__farmer=farmer)
        .prefetch_related("negotiations")
        .order_by("-created_at")
    )

    return render(
        request,
        "core/farmer_investment_requests.html",
        {
            "farmer": farmer,
            "investment_requests": investment_requests,
        },
    )


# --------------------------------------------------
# FARMER ACCEPTS, REJECTS, OR COUNTERS AN OFFER
# --------------------------------------------------

@login_required
def update_investment_request(request, request_id, action):
    if request.method != "POST":
        return redirect("farmer_investment_requests")

    farmer = get_farmer_or_none(request.user)

    if farmer is None:
        return redirect("farmer_login")
    if not require_verified_account(request, farmer):
        return redirect("farmer_investment_requests")

    investment_request = get_object_or_404(
        investment_request_queryset(),
        id=request_id,
        crop__land__farmer=farmer,
    )

    farmer_confirmation_pending = (
        investment_request.status == "accepted"
        and investment_request.agreement_confirmed_by_investor
        and not investment_request.agreement_confirmed_by_farmer
    )
    if investment_request.status not in ["pending", "negotiating"] and not farmer_confirmation_pending:
        messages.info(
            request,
            "This request can no longer be changed.",
        )
        return redirect("farmer_investment_requests")

    investor_user = investment_request.investor.user

    if action == "reject":
        investment_request.status = "rejected"
        investment_request.save(
            update_fields=["status", "updated_at"]
        )

        notify_user(
            investor_user,
            "Investment proposal declined",
            (
                f"Your proposal for "
                f"{investment_request.crop.crop_name} was declined."
            ),
            investment_request,
        )

        messages.success(request, "Investment proposal rejected.")
        return redirect("farmer_investment_requests")

    if action == "accept":
        if investment_request.status == "pending":
            investment_request.agreed_investment_amount = investment_request.investment_amount
            investment_request.agreed_investor_share = investment_request.requested_investor_share
            investment_request.agreed_farmer_share = investment_request.requested_farmer_share
        elif not (
            investment_request.status == "accepted"
            and investment_request.agreement_confirmed_by_investor
        ):
            messages.error(request, "There are no terms awaiting your confirmation.")
            return redirect("farmer_investment_requests")
        investment_request.agreement_confirmed_by_farmer = True
        if investment_request.agreement_confirmed_by_investor:
            investment_request.agreement_date = timezone.now()
        investment_request.status = "accepted"
        investment_request.save()

        agreement_ready = (
            investment_request.agreement_confirmed_by_farmer
            and investment_request.agreement_confirmed_by_investor
        )
        agreement_target = (
            reverse("agreement_document", kwargs={"request_id": investment_request.id})
            if agreement_ready
            else reverse("investor_dashboard") + "#investor-requests"
        )

        notify_user(
            investor_user,
            "Investment agreement ready" if agreement_ready else "Investment proposal accepted",
            (
                f"Both parties confirmed the terms for {investment_request.crop.crop_name}. "
                "Open the agreement to see the shared contact details."
                if agreement_ready else
                f"The farmer confirmed the proposal for {investment_request.crop.crop_name}. "
                "Confirm the terms in Sempulam to complete the agreement."
            ),
            investment_request,
            target_url=agreement_target,
        )

        messages.success(
            request,
            "Both parties confirmed. The agreement now includes your shared contact details."
            if agreement_ready else
            "Terms accepted. The investor must confirm to complete the agreement.",
        )
        return redirect("farmer_investment_requests")

    if action == "counter":
        amount_value = request.POST.get(
            "proposed_investment_amount",
            str(investment_request.investment_amount),
        ).strip()

        investor_share_value = request.POST.get(
            "proposed_investor_share",
            str(investment_request.requested_investor_share),
        ).strip()

        farmer_share_value = request.POST.get(
            "proposed_farmer_share", ""
        ).strip()

        response_message = request.POST.get(
            "farmer_response_message", ""
        ).strip()

        if not valid_amount(amount_value):
            messages.error(
                request,
                "Enter a valid proposed investment amount.",
            )
            return redirect("farmer_investment_requests")

        if not valid_percentage(investor_share_value):
            messages.error(request, "Enter a valid investor share.")
            return redirect("farmer_investment_requests")

        investor_share = Decimal(investor_share_value)

        if not farmer_share_value:
            farmer_share = Decimal("100") - investor_share
        elif valid_percentage(farmer_share_value):
            farmer_share = Decimal(farmer_share_value)
        else:
            messages.error(request, "Enter a valid farmer share.")
            return redirect("farmer_investment_requests")

        if not shares_add_to_100(farmer_share, investor_share):
            messages.error(
                request,
                "Farmer and investor shares must total 100%.",
            )
            return redirect("farmer_investment_requests")

        amount = Decimal(amount_value)

        with transaction.atomic():
            InvestmentNegotiation.objects.create(
                investment_request=investment_request,
                offered_by="farmer",
                investment_amount=amount,
                investor_profit_share=investor_share,
                farmer_profit_share=farmer_share,
                requirements=investment_request.investor_requirements,
                message=response_message,
            )

            investment_request.proposed_investment_amount = amount
            investment_request.proposed_investor_share = investor_share
            investment_request.proposed_farmer_share = farmer_share
            investment_request.farmer_response_message = response_message
            investment_request.agreement_confirmed_by_farmer = False
            investment_request.agreement_confirmed_by_investor = False
            investment_request.status = "negotiating"
            investment_request.save()

            notify_user(
                investor_user,
                "Farmer sent a counter-offer",
                (
                    f"The farmer sent a counter-offer for "
                    f"{investment_request.crop.crop_name}: "
                    f"investment ₹{amount}, investor share "
                    f"{investor_share}%, farmer share "
                    f"{farmer_share}%. Review it in Sempulam."
                ),
                investment_request,
            )

        messages.success(request, "Your counter-offer has been sent.")
        return redirect("farmer_investment_requests")

    messages.error(request, "Unknown request action.")
    return redirect("farmer_investment_requests")


# --------------------------------------------------
# INVESTOR RESPONDS TO A FARMER'S COUNTER-OFFER
# --------------------------------------------------

@login_required
def respond_to_counter_offer(request, request_id, action):
    if request.method != "POST":
        return redirect("investor_dashboard")

    investor = get_investor_or_none(request.user)

    if investor is None:
        return redirect("investor_login")
    if not require_verified_account(request, investor):
        return redirect("investor_dashboard")

    investment_request = get_object_or_404(
        investment_request_queryset(),
        id=request_id,
        investor=investor,
    )

    if investment_request.status != "negotiating":
        messages.error(
            request,
            "There is no active counter-offer to respond to.",
        )
        return redirect("investor_dashboard")

    if action == "accept":
        amount = investment_request.proposed_investment_amount
        investor_share = investment_request.proposed_investor_share
        farmer_share = investment_request.proposed_farmer_share

        if amount is None or investor_share is None or farmer_share is None:
            messages.error(request, "The counter-offer is incomplete.")
            return redirect("investor_dashboard")

        if (
            not valid_amount(amount)
            or not valid_percentage(investor_share)
            or not valid_percentage(farmer_share)
            or not shares_add_to_100(farmer_share, investor_share)
        ):
            messages.error(request, "The counter-offer terms are invalid.")
            return redirect("investor_dashboard")

        investment_request.agreed_investment_amount = amount
        investment_request.agreed_investor_share = investor_share
        investment_request.agreed_farmer_share = farmer_share

        # The investor has accepted the proposed terms.
        # Do not mark the farmer as having independently reconfirmed them.
        investment_request.agreement_confirmed_by_investor = True
        investment_request.agreement_confirmed_by_farmer = False
        investment_request.agreement_date = None
        investment_request.status = "accepted"
        investment_request.save()

        notify_user(
            investment_request.crop.land.farmer.user,
            "Investor accepted your counter-offer",
            (
                f"{investor.name} accepted the counter-offer for "
                f"{investment_request.crop.crop_name}. "
                "The agreement is awaiting the farmer's confirmation."
            ),
            investment_request,
        )

        messages.success(
            request,
            "Counter-offer accepted. Farmer confirmation is still required.",
        )

    elif action == "reject":
        investment_request.status = "rejected"
        investment_request.save(
            update_fields=["status", "updated_at"]
        )

        notify_user(
            investment_request.crop.land.farmer.user,
            "Counter-offer declined",
            (
                f"{investor.name} declined the counter-offer for "
                f"{investment_request.crop.crop_name}."
            ),
            investment_request,
        )

        messages.info(request, "Counter-offer declined.")

    else:
        messages.error(request, "Unknown response action.")

    return redirect("investor_dashboard")


@login_required
def confirm_investment_agreement(request, request_id, action):
    if request.method != "POST":
        return redirect("investor_dashboard")

    investor = get_investor_or_none(request.user)
    if investor is None:
        return redirect("investor_login")
    if not require_verified_account(request, investor):
        return redirect("investor_dashboard")

    investment_request = get_object_or_404(
        investment_request_queryset(), id=request_id, investor=investor
    )
    if (
        investment_request.status != "accepted"
        or not investment_request.agreement_confirmed_by_farmer
        or investment_request.agreement_confirmed_by_investor
    ):
        messages.error(request, "There are no farmer-approved terms awaiting your confirmation.")
        return redirect("investor_dashboard")

    if action == "confirm":
        investment_request.agreement_confirmed_by_investor = True
        investment_request.agreement_date = timezone.now()
        investment_request.save(update_fields=[
            "agreement_confirmed_by_investor", "agreement_date", "updated_at"
        ])
        notify_user(
            investment_request.crop.land.farmer.user,
            "Investment agreement confirmed",
            f"{investor.name} confirmed the agreement for {investment_request.crop.crop_name}. Open it to see each other's contact details.",
            investment_request,
            target_url=reverse("agreement_document", kwargs={"request_id": investment_request.id}),
        )
        messages.success(request, "Agreement confirmed. It now includes both parties' contact details.")
    elif action == "decline":
        investment_request.status = "rejected"
        investment_request.save(update_fields=["status", "updated_at"])
        notify_user(
            investment_request.crop.land.farmer.user,
            "Investment agreement declined",
            f"{investor.name} declined the proposed agreement for {investment_request.crop.crop_name}.",
            investment_request,
        )
        messages.info(request, "Agreement terms declined.")
    else:
        messages.error(request, "Unknown agreement action.")
    return redirect("investor_dashboard")


@login_required
def agreement_document(request, request_id):
    farmer = get_farmer_or_none(request.user)
    investor = get_investor_or_none(request.user)
    filters = {"id": request_id}
    if farmer:
        filters["crop__land__farmer"] = farmer
    elif investor:
        filters["investor"] = investor
    else:
        messages.error(request, "Only the farmer and investor can view this agreement.")
        return redirect("home")

    agreement = get_object_or_404(investment_request_queryset(), **filters)
    if not (
        agreement.status == "accepted"
        and agreement.agreement_confirmed_by_farmer
        and agreement.agreement_confirmed_by_investor
    ):
        messages.error(request, "Both parties must confirm before the agreement is available.")
        return redirect("farmer_dashboard" if farmer else "investor_dashboard")

    return render(request, "core/agreement_document.html", {"agreement": agreement})


# --------------------------------------------------
# LOGOUT
# --------------------------------------------------

@login_required
def user_logout(request):
    logout(request)
    return redirect("home")

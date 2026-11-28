from django.db import models
from django.db.models import Q
from django.contrib.auth.models import User
from .storage import PrivateIdentityStorage, PrivateLandDocumentStorage


private_identity_storage = PrivateIdentityStorage()
private_land_document_storage = PrivateLandDocumentStorage()


ACCOUNT_VERIFICATION_STATUSES = [
    ("pending", "Waiting for staff review"),
    ("verified", "Verified by staff"),
    ("needs_update", "Document update requested"),
]


class AccountVerificationFields(models.Model):
    verification_status = models.CharField(
        max_length=20,
        choices=ACCOUNT_VERIFICATION_STATUSES,
        default="pending",
    )
    verification_note = models.CharField(max_length=500, blank=True)
    verification_reviewed_at = models.DateTimeField(null=True, blank=True)
    verification_reviewed_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )

    class Meta:
        abstract = True


class Farmer(AccountVerificationFields, models.Model):
    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        null=True,
        blank=True
    )
    name = models.CharField(max_length=100)
    phone = models.CharField(max_length=15)
    email = models.EmailField(unique=True)
    address = models.TextField()
    aadhaar_number = models.CharField(max_length=12, blank=True)
    aadhaar_image = models.ImageField(upload_to="farmers/", storage=private_identity_storage, blank=True, null=True)
    farmer_photo = models.ImageField(upload_to="farmers/", blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class Land(models.Model):
    TENURE_CHOICES = [
        ("owned", "Owned by me"),
        ("leased", "Leased from a landowner"),
    ]

    farmer = models.ForeignKey(
        Farmer,
        on_delete=models.CASCADE,
        related_name="lands"
    )
    location = models.CharField(max_length=200)
    district = models.CharField(max_length=100)
    state = models.CharField(max_length=100)
    area_acres = models.DecimalField(max_digits=10, decimal_places=2)
    soil_type = models.CharField(max_length=100)
    tenure_type = models.CharField(max_length=10, choices=TENURE_CHOICES, default="owned")
    land_photo = models.ImageField(
        upload_to="land_photos/",
        blank=True,
        null=True
    )
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    land_document = models.FileField(
        upload_to="land_documents/",
        storage=private_land_document_storage,
        blank=True,
        null=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.farmer.name} - {self.location}"


class Crop(models.Model):
    land = models.ForeignKey(
        Land,
        on_delete=models.CASCADE,
        related_name="crops"
    )
    crop_name = models.CharField(max_length=100)
    variety = models.CharField(max_length=100, blank=True)
    cultivation_area = models.DecimalField(
        max_digits=10,
        decimal_places=2
    )
    expected_quantity = models.DecimalField(
        max_digits=12,
        decimal_places=2
    )
    expected_harvest_date = models.DateField()
    expected_selling_price = models.DecimalField(
        max_digits=10,
        decimal_places=2
    )

    # Farmer's investment offer
    investment_required = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=0
    )
    urgent_funding = models.BooleanField(default=False)
    funding_needed_by = models.DateField(null=True, blank=True)
    urgent_funding_reason = models.TextField(blank=True)
    farmer_profit_share = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=70
    )
    investor_profit_share = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=30
    )
    cultivation_duration_months = models.PositiveIntegerField(default=6)
    investment_description = models.TextField(blank=True)
    is_open_for_investment = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.crop_name} - {self.land.farmer.name}"


class Investor(AccountVerificationFields, models.Model):
    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE
    )
    name = models.CharField(max_length=100)
    phone = models.CharField(max_length=15)
    email = models.EmailField(unique=True)
    address = models.TextField()
    identity_document_type = models.CharField(
        max_length=10,
        choices=[("aadhaar", "Aadhaar"), ("pan", "PAN")],
        default="aadhaar",
    )
    identity_number = models.CharField(max_length=20, blank=True)
    identity_document = models.ImageField(upload_to="investors/", storage=private_identity_storage, blank=True, null=True)
    investor_photo = models.ImageField(upload_to="investors/", blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class BuyerProfile(AccountVerificationFields, models.Model):
    BUYER_TYPES = [("individual", "Individual"), ("business", "Business")]
    IDENTITY_DOCUMENT_TYPES = [
        ("aadhaar", "Aadhaar"),
        ("pan", "PAN"),
        ("business", "Business registration proof (GSTIN / CIN)")
    ]

    user = models.OneToOneField(User, on_delete=models.CASCADE)
    buyer_type = models.CharField(max_length=12, choices=BUYER_TYPES, default="individual")
    name = models.CharField(max_length=120, help_text="Your name or the contact person's name")
    business_name = models.CharField(max_length=160, blank=True)
    phone = models.CharField(max_length=15)
    email = models.EmailField(unique=True)
    address = models.TextField()
    profile_photo = models.ImageField(upload_to="buyers/", blank=True, null=True)
    identity_document_type = models.CharField(
        max_length=12,
        choices=IDENTITY_DOCUMENT_TYPES,
        default="aadhaar",
    )
    identity_document_number = models.CharField(max_length=30, blank=True, default="")
    identity_document = models.FileField(upload_to="buyers/", storage=private_identity_storage, blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.business_name or self.name


class BuyerRequirement(models.Model):
    STATUS_CHOICES = [
        ("review", "Waiting for review"),
        ("open", "Open"),
        ("closed", "Closed"),
        ("filled", "Filled"),
    ]

    buyer = models.ForeignKey(BuyerProfile, on_delete=models.CASCADE, related_name="requirements")
    crop_name = models.CharField(max_length=100)
    variety = models.CharField(max_length=100, blank=True)
    quantity_kg = models.DecimalField(max_digits=12, decimal_places=2)
    target_price_per_kg = models.DecimalField(max_digits=10, decimal_places=2)
    delivery_date = models.DateField()
    delivery_location = models.CharField(max_length=200)
    district = models.CharField(max_length=100)
    state = models.CharField(max_length=100)
    details = models.TextField(blank=True)
    open_bidding = models.BooleanField(default=False)
    bidding_start = models.DateTimeField(null=True, blank=True)
    bidding_deadline = models.DateTimeField(null=True, blank=True)
    voice_turn_user = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="buyer_auction_voice_turns",
    )
    voice_turn_expires_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="review")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["delivery_date", "-created_at"]

    def __str__(self):
        return f"{self.quantity_kg} kg {self.crop_name} for {self.delivery_date}"


class CropSaleAuction(models.Model):
    STATUS_CHOICES = [
        ("awaiting_farmer", "Waiting for farmer approval"),
        ("review", "Waiting for staff review"),
        ("open", "Open"),
        ("awarded", "Awarded"),
        ("unsold", "Ended without bids"),
        ("cancelled", "Cancelled"),
        ("rejected", "Rejected"),
    ]

    crop = models.ForeignKey(Crop, on_delete=models.CASCADE, related_name="sale_auctions")
    seller_farmer = models.ForeignKey(
        Farmer, on_delete=models.CASCADE, related_name="sale_auctions"
    )
    seller_investor = models.ForeignKey(
        Investor, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="sale_auctions",
    )
    quantity_kg = models.DecimalField(max_digits=12, decimal_places=2)
    starting_price_per_kg = models.DecimalField(max_digits=10, decimal_places=2)
    minimum_increment_per_kg = models.DecimalField(max_digits=10, decimal_places=2, default=100)
    bidding_start = models.DateTimeField()
    bidding_deadline = models.DateTimeField()
    voice_turn_user = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="seller_auction_voice_turns",
    )
    voice_turn_expires_at = models.DateTimeField(null=True, blank=True)
    delivery_date = models.DateField()
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="review")
    created_at = models.DateTimeField(auto_now_add=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    awarded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["bidding_start", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["crop"],
                condition=Q(status__in=["awaiting_farmer", "review", "open"]),
                name="one_active_sale_auction_per_crop",
            )
        ]

    def __str__(self):
        return f"{self.quantity_kg} kg {self.crop.crop_name} sale auction"


class CropSaleAuctionBid(models.Model):
    auction = models.ForeignKey(
        CropSaleAuction, on_delete=models.CASCADE, related_name="bids"
    )
    buyer = models.ForeignKey(
        BuyerProfile, on_delete=models.CASCADE, related_name="crop_auction_bids"
    )
    amount_per_kg = models.DecimalField(max_digits=10, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-amount_per_kg", "created_at"]

    def __str__(self):
        return f"INR {self.amount_per_kg}/kg on {self.auction}"


class CropBid(models.Model):
    STATUS_CHOICES = [
        ("awaiting_farmer", "Waiting for farmer approval"),
        ("pending", "Pending"),
        ("accepted", "Accepted"),
        ("declined", "Declined"),
    ]

    requirement = models.ForeignKey(BuyerRequirement, on_delete=models.CASCADE, related_name="bids")
    farmer = models.ForeignKey(Farmer, on_delete=models.CASCADE, related_name="crop_bids")
    investor = models.ForeignKey(Investor, on_delete=models.CASCADE, related_name="crop_bids", null=True, blank=True)
    crop = models.ForeignKey(Crop, on_delete=models.SET_NULL, related_name="buyer_bids", null=True, blank=True)
    quantity_kg = models.DecimalField(max_digits=12, decimal_places=2)
    price_per_kg = models.DecimalField(max_digits=10, decimal_places=2)
    message = models.TextField(blank=True)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="pending")
    created_at = models.DateTimeField(auto_now_add=True)
    accepted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["requirement", "farmer"],
                condition=Q(investor__isnull=True),
                name="one_farmer_bid_per_requirement",
            ),
            models.UniqueConstraint(
                fields=["requirement", "investor"],
                condition=Q(investor__isnull=False),
                name="one_investor_bid_per_requirement",
            ),
        ]

    def __str__(self):
        seller = self.investor.name if self.investor_id else self.farmer.name
        return f"{seller}'s offer for {self.requirement.crop_name}"


class CropBidRevision(models.Model):
    """Public price/quantity history for an open buyer auction."""

    bid = models.ForeignKey(CropBid, on_delete=models.CASCADE, related_name="revisions")
    quantity_kg = models.DecimalField(max_digits=12, decimal_places=2)
    price_per_kg = models.DecimalField(max_digits=10, decimal_places=2)
    message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"INR {self.price_per_kg}/kg for {self.bid.requirement.crop_name}"


class InvestmentRequest(models.Model):
    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("negotiating", "Negotiating"),
        ("accepted", "Accepted"),
        ("rejected", "Rejected"),
        ("withdrawn", "Withdrawn"),
    ]

    investor = models.ForeignKey(
        Investor,
        on_delete=models.CASCADE,
        related_name="investment_requests"
    )
    crop = models.ForeignKey(
        Crop,
        on_delete=models.CASCADE,
        related_name="investment_requests"
    )

    # Investor's proposal
    investment_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=0
    )
    requested_investor_share = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=30
    )
    requested_farmer_share = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=70
    )
    investor_requirements = models.TextField(blank=True)
    message = models.TextField(blank=True)

    # Current negotiation terms
    proposed_investor_share = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True
    )
    proposed_farmer_share = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True
    )
    proposed_investment_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True
    )
    farmer_response_message = models.TextField(blank=True)

    # Final agreed terms
    agreed_investment_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True
    )
    agreed_investor_share = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True
    )
    agreed_farmer_share = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True
    )
    agreement_confirmed_by_farmer = models.BooleanField(default=False)
    agreement_confirmed_by_investor = models.BooleanField(default=False)
    agreement_date = models.DateTimeField(null=True, blank=True)

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="pending"
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return (
            f"{self.investor.name} → "
            f"{self.crop.crop_name} ({self.status})"
        )


class InvestmentNegotiation(models.Model):
    """Records individual offers and counter-offers."""

    OFFERED_BY_CHOICES = [
        ("investor", "Investor"),
        ("farmer", "Farmer"),
    ]

    investment_request = models.ForeignKey(
        InvestmentRequest,
        on_delete=models.CASCADE,
        related_name="negotiations"
    )
    offered_by = models.CharField(
        max_length=20,
        choices=OFFERED_BY_CHOICES
    )
    investment_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2
    )
    investor_profit_share = models.DecimalField(
        max_digits=5,
        decimal_places=2
    )
    farmer_profit_share = models.DecimalField(
        max_digits=5,
        decimal_places=2
    )
    requirements = models.TextField(blank=True)
    message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return (
            f"{self.offered_by} offer for "
            f"{self.investment_request.crop.crop_name}"
        )


class Notification(models.Model):
    recipient = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="notifications"
    )
    investment_request = models.ForeignKey(
        InvestmentRequest,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="notifications"
    )
    title = models.CharField(max_length=150)
    message = models.TextField()
    target_url = models.CharField(max_length=255, blank=True)
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.title} - {self.recipient.username}"


class InvestmentPayment(models.Model):
    PAYMENT_METHODS = [
        ("upi", "UPI"),
        ("bank_transfer", "Bank transfer"),
        ("cash", "Cash"),
        ("other", "Other"),
    ]
    STATUSES = [
        ("pending", "Waiting for farmer confirmation"),
        ("confirmed", "Farmer confirmed receipt"),
        ("rejected", "Receipt not confirmed"),
    ]

    investment_request = models.ForeignKey(
        InvestmentRequest, on_delete=models.CASCADE, related_name="payments"
    )
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    payment_date = models.DateField()
    payment_method = models.CharField(max_length=20, choices=PAYMENT_METHODS)
    reference_number = models.CharField(max_length=120, blank=True)
    proof = models.FileField(upload_to="investment_payment_proofs/", blank=True, null=True)
    note = models.TextField(blank=True)
    status = models.CharField(max_length=12, choices=STATUSES, default="pending")
    review_note = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"INR {self.amount} payment for {self.investment_request.crop.crop_name}"


class CropInsurancePolicy(models.Model):
    STATUSES = [
        ("pending", "Waiting for staff verification"),
        ("verified", "Verified by staff"),
        ("rejected", "Could not be verified"),
    ]

    crop = models.ForeignKey(Crop, on_delete=models.CASCADE, related_name="insurance_policies")
    provider = models.CharField(max_length=160)
    policy_number = models.CharField(max_length=100)
    coverage_amount = models.DecimalField(max_digits=12, decimal_places=2)
    premium_amount = models.DecimalField(max_digits=12, decimal_places=2)
    start_date = models.DateField()
    end_date = models.DateField()
    policy_document = models.FileField(upload_to="crop_insurance_policies/", blank=True, null=True)
    notes = models.TextField(blank=True)
    status = models.CharField(max_length=12, choices=STATUSES, default="pending")
    verification_note = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    verified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["crop", "policy_number"],
                name="one_policy_number_per_crop",
            )
        ]

    def __str__(self):
        return f"{self.provider} policy for {self.crop.crop_name}"


class SempulamInsuranceApplication(models.Model):
    """Application record for Sempulam's proposed individual-land crop plan."""

    STATUSES = [
        ("submitted", "Application submitted"),
        ("reviewing", "Land and crop assessment"),
        ("approved", "Application approved"),
        ("declined", "Application declined"),
    ]

    farmer = models.ForeignKey(Farmer, on_delete=models.CASCADE, related_name="sempulam_insurance_applications")
    crop = models.ForeignKey(Crop, on_delete=models.CASCADE, related_name="sempulam_insurance_applications")
    plan_name = models.CharField(max_length=80, default="Sempulam Individual Land Plan")
    proposed_premium = models.DecimalField(max_digits=10, decimal_places=2, default=4000)
    status = models.CharField(max_length=12, choices=STATUSES, default="submitted")
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Sempulam insurance application for {self.crop.crop_name} ({self.farmer.name})"

from django import forms
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from pathlib import Path
from django.utils import timezone
from .models import (
    Farmer, Land, Crop, Investor, BuyerProfile, BuyerRequirement, CropBid,
    CropSaleAuction,
    InvestmentPayment, CropInsurancePolicy, SempulamInsuranceApplication,
)


class FarmerForm(forms.ModelForm):

    username = forms.CharField(
        max_length=150,
        label="Username"
    )

    password = forms.CharField(
        widget=forms.PasswordInput,
        label="Password"
    )

    aadhaar_number = forms.CharField(
        max_length=12,
        label="Aadhaar number",
        help_text="Enter the 12 digit number. Upload a clear image of the card.",
    )

    class Meta:
        model = Farmer
        fields = [
            "username",
            "password",
            "name",
            "phone",
            "email",
            "address",
            "aadhaar_number",
            "aadhaar_image",
            "farmer_photo",
        ]
        help_texts = {
            "aadhaar_image": "Upload a clear JPG or PNG (up to 5 MB). Staff review it before marketplace actions are unlocked.",
        }

    def clean_aadhaar_number(self):
        value = self.cleaned_data["aadhaar_number"].replace(" ", "")
        if not value.isdigit() or len(value) != 12:
            raise forms.ValidationError("Enter a valid 12 digit Aadhaar number.")
        return value

    def clean_aadhaar_image(self):
        image = self.cleaned_data.get("aadhaar_image")
        if image and image.size > 5 * 1024 * 1024:
            raise forms.ValidationError("The document image must be 5 MB or smaller.")
        return image

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["aadhaar_image"].required = True
        self.fields["farmer_photo"].required = True


class LandForm(forms.ModelForm):

    class Meta:
        model = Land
        fields = [
            "location",
            "district",
            "state",
            "area_acres",
            "soil_type",
            "tenure_type",
            "land_photo",
            "latitude",
            "longitude",
            "land_document",
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["latitude"].help_text = "GPS latitude (use the location button below)."
        self.fields["longitude"].help_text = "GPS longitude (use the location button below)."
        self.fields["tenure_type"].label = "Your relationship to this land"
        self.fields["land_photo"].help_text = "Choose a land photo to preview it before saving."
        self.fields["land_document"].label = self._document_label()
        self.fields["land_document"].help_text = self._document_help()
        self.fields["land_photo"].required = True
        self.fields["land_document"].required = True

    def _selected_tenure(self):
        return self.data.get(self.add_prefix("tenure_type")) or getattr(self.instance, "tenure_type", "owned") or "owned"

    def _document_label(self):
        return "Lease agreement or landowner permission document" if self._selected_tenure() == "leased" else "Ownership proof (such as patta or title document)"

    def _document_help(self):
        return "Upload a PDF, JPG, or PNG up to 10 MB. This document is private and only available to you."

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("tenure_type") == "leased" and not cleaned.get("land_document"):
            self.add_error("land_document", "Upload the lease agreement or landowner permission document for leased land.")
        elif cleaned.get("tenure_type") == "owned" and not cleaned.get("land_document"):
            self.add_error("land_document", "Upload proof that you own this land.")
        return cleaned

    def clean_land_document(self):
        document = self.cleaned_data.get("land_document")
        if not document:
            return document
        if Path(document.name).suffix.casefold() not in {".pdf", ".jpg", ".jpeg", ".png"}:
            raise forms.ValidationError("Upload the land document as a PDF, JPG, or PNG file.")
        if document.size > 10 * 1024 * 1024:
            raise forms.ValidationError("The land document must be 10 MB or smaller.")
        return document


class LandTenureUpdateForm(forms.ModelForm):
    class Meta:
        model = Land
        fields = ["tenure_type", "land_document"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["tenure_type"].label = "Your relationship to this land"
        tenure_type = self.data.get(self.add_prefix("tenure_type")) or self.instance.tenure_type
        self.fields["land_document"].label = (
            "Lease agreement or landowner permission document"
            if tenure_type == "leased"
            else "Ownership proof (such as patta or title document)"
        )
        self.fields["land_document"].required = True
        self.fields["land_document"].help_text = "Upload a PDF, JPG, or PNG up to 10 MB. The replacement proof is stored privately."

    def clean_land_document(self):
        document = self.cleaned_data.get("land_document")
        if not document:
            raise forms.ValidationError("Upload the proof document for the selected land type.")
        if Path(document.name).suffix.casefold() not in {".pdf", ".jpg", ".jpeg", ".png"}:
            raise forms.ValidationError("Upload the land document as a PDF, JPG, or PNG file.")
        if document.size > 10 * 1024 * 1024:
            raise forms.ValidationError("The land document must be 10 MB or smaller.")
        return document


class CropForm(forms.ModelForm):

    class Meta:
        model = Crop
        fields = [
            "crop_name",
            "variety",
            "cultivation_area",
            "expected_quantity",
            "expected_harvest_date",
            "expected_selling_price",
            "investment_required",
            "urgent_funding",
            "funding_needed_by",
            "urgent_funding_reason",
            "cultivation_duration_months",
            "farmer_profit_share",
            "investor_profit_share",
            "investment_description",
        ]

        widgets = {
            "expected_harvest_date": forms.DateInput(
                attrs={"type": "date"}
            ),
            "funding_needed_by": forms.DateInput(attrs={"type": "date"}),
        }
        labels = {
            "cultivation_area": "Cultivation area (acres)",
            "expected_quantity": "Expected harvest quantity (quintals)",
            "expected_selling_price": "Expected selling price (INR per quintal)",
            "urgent_funding": "I need this investment urgently",
            "funding_needed_by": "Date funding is needed",
            "urgent_funding_reason": "Why is funding needed by this date?",
        }

        help_texts = {
            "expected_quantity": "Enter your estimated harvest. 1 quintal = 100 kg; this is used to estimate gross sales.",
            "cultivation_duration_months": "Used to estimate the harvest month from today. You can adjust the expected harvest date below.",
            "expected_harvest_date": "The price forecast below uses this harvest month and year.",
            "expected_selling_price": "Your planning price per quintal. The forecast range appears here once you enter a crop and harvest date.",
            "urgent_funding": "Optional. Mark the plan urgent if the funds are time-sensitive. Investors will see the deadline and reason.",
            "funding_needed_by": "Choose a future date by which you need the funds.",
            "urgent_funding_reason": "Explain the urgent need so investors can assess it. Do not include private bank or identity details.",
        }

    def clean(self):
        cleaned = super().clean()
        farmer_share = cleaned.get("farmer_profit_share")
        investor_share = cleaned.get("investor_profit_share")
        if (
            farmer_share is not None
            and investor_share is not None
            and farmer_share + investor_share != 100
        ):
            raise forms.ValidationError(
                "Farmer and investor profit shares must total 100%."
            )
        if cleaned.get("urgent_funding"):
            if not cleaned.get("investment_required") or cleaned["investment_required"] <= 0:
                self.add_error("investment_required", "Enter the amount you urgently need.")
            deadline = cleaned.get("funding_needed_by")
            if not deadline:
                self.add_error("funding_needed_by", "Choose the date by which you need the funds.")
            elif deadline <= timezone.localdate():
                self.add_error("funding_needed_by", "Choose a future funding deadline.")
            if not cleaned.get("urgent_funding_reason"):
                self.add_error("urgent_funding_reason", "Explain why the funding is time-sensitive.")
            if (
                farmer_share is not None
                and investor_share is not None
                and investor_share <= farmer_share
            ):
                self.add_error(
                    "investor_profit_share",
                    "For an urgent funding offer, the proposed investor profit share must be higher than the farmer share.",
                )
        return cleaned


class InvestorForm(forms.ModelForm):

    username = forms.CharField(
        max_length=150,
        label="Username"
    )

    password = forms.CharField(
        widget=forms.PasswordInput,
        label="Password"
    )

    confirm_password = forms.CharField(
        widget=forms.PasswordInput,
        label="Confirm Password"
    )

    class Meta:
        model = Investor
        fields = [
            "username",
            "password",
            "confirm_password",
            "name",
            "phone",
            "email",
            "address",
            "identity_document_type",
            "identity_number",
            "identity_document",
            "investor_photo",
        ]

        labels = {
            "identity_document_type": "Identity document (PAN or Aadhaar)",
            "identity_number": "PAN or Aadhaar number",
            "identity_document": "Photo of PAN or Aadhaar card",
            "investor_photo": "Your photo",
        }
        help_texts = {
            "identity_document": "Upload a clear JPG or PNG (up to 5 MB). Staff review it before marketplace actions are unlocked.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["identity_number"].required = True
        self.fields["identity_document"].required = True
        self.fields["investor_photo"].required = True

    def clean_identity_number(self):
        value = self.cleaned_data["identity_number"].strip().upper().replace(" ", "")
        document_type = self.cleaned_data.get("identity_document_type")
        if document_type == "aadhaar" and (not value.isdigit() or len(value) != 12):
            raise forms.ValidationError("Enter a valid 12 digit Aadhaar number.")
        if document_type == "pan" and (
            len(value) != 10
            or not value[:5].isalpha()
            or not value[5:9].isdigit()
            or not value[9].isalpha()
        ):
            raise forms.ValidationError("Enter a valid 10 character PAN number.")
        return value

    def clean_identity_document(self):
        image = self.cleaned_data.get("identity_document")
        if image and image.size > 5 * 1024 * 1024:
            raise forms.ValidationError("The document image must be 5 MB or smaller.")
        return image

    def clean(self):

        cleaned_data = super().clean()

        password = cleaned_data.get("password")
        confirm_password = cleaned_data.get("confirm_password")

        if password and confirm_password:

            if password != confirm_password:

                raise forms.ValidationError(
                    "Passwords do not match."
                )

        return cleaned_data


class BuyerRegistrationForm(forms.ModelForm):
    username = forms.CharField(max_length=150, label="Username")
    password = forms.CharField(widget=forms.PasswordInput, label="Password")
    confirm_password = forms.CharField(widget=forms.PasswordInput, label="Confirm password")

    class Meta:
        model = BuyerProfile
        fields = [
            "username", "password", "confirm_password", "buyer_type", "name",
            "business_name", "phone", "email", "address", "profile_photo",
            "identity_document_type", "identity_document_number", "identity_document",
        ]
        labels = {
            "name": "Your name / contact person",
            "profile_photo": "Profile photo (optional)",
            "identity_document_type": "Identity document type",
            "identity_document_number": "ID or business registration number",
            "identity_document": "Identity document image or PDF",
        }
        help_texts = {
            "identity_document": "Staff review this document before your account can post requests or accept deals.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["identity_document"].required = True
        self.fields["identity_document_number"].required = True

    def clean_identity_document_number(self):
        value = self.cleaned_data["identity_document_number"].strip().upper().replace(" ", "")
        document_type = self.cleaned_data.get("identity_document_type")
        if document_type == "aadhaar" and (not value.isdigit() or len(value) != 12):
            raise forms.ValidationError("Enter a valid 12 digit Aadhaar number.")
        if document_type == "pan" and (
            len(value) != 10
            or not value[:5].isalpha()
            or not value[5:9].isdigit()
            or not value[9].isalpha()
        ):
            raise forms.ValidationError("Enter a valid 10 character PAN number.")
        if document_type == "business" and len(value) < 6:
            raise forms.ValidationError("Enter the registration number shown on the business document.")
        return value

    def clean_identity_document(self):
        document = self.cleaned_data["identity_document"]
        if not document:
            return document
        extension = Path(document.name).suffix.casefold()
        if extension not in {".jpg", ".jpeg", ".png", ".pdf"}:
            raise forms.ValidationError("Upload a JPG, PNG, or PDF document.")
        if document.size > 5 * 1024 * 1024:
            raise forms.ValidationError("The document must be 5 MB or smaller.")
        return document

    def clean(self):
        cleaned = super().clean()
        password = cleaned.get("password")
        if password:
            try:
                candidate_user = User(
                    username=cleaned.get("username", ""),
                    email=cleaned.get("email", ""),
                )
                validate_password(password, candidate_user)
            except forms.ValidationError as error:
                self.add_error("password", error)
        if password and password != cleaned.get("confirm_password"):
            self.add_error("confirm_password", "Passwords do not match.")
        if cleaned.get("buyer_type") == "business" and not cleaned.get("business_name"):
            self.add_error("business_name", "Enter your business name.")
        document_type = cleaned.get("identity_document_type")
        buyer_type = cleaned.get("buyer_type")
        if buyer_type == "business" and document_type != "business":
            self.add_error("identity_document_type", "Business accounts must submit a business registration document.")
        if buyer_type == "individual" and document_type == "business":
            self.add_error("identity_document_type", "Choose Aadhaar or PAN for an individual account.")
        return cleaned


class FarmerVerificationResubmissionForm(forms.ModelForm):
    class Meta:
        model = Farmer
        fields = ["aadhaar_number", "aadhaar_image"]
        labels = {"aadhaar_number": "Aadhaar number", "aadhaar_image": "Updated Aadhaar document image"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["aadhaar_image"].required = True

    def clean_aadhaar_number(self):
        value = self.cleaned_data["aadhaar_number"].replace(" ", "")
        if not value.isdigit() or len(value) != 12:
            raise forms.ValidationError("Enter a valid 12 digit Aadhaar number.")
        return value

    def clean_aadhaar_image(self):
        image = self.cleaned_data.get("aadhaar_image")
        if image and image.size > 5 * 1024 * 1024:
            raise forms.ValidationError("The document image must be 5 MB or smaller.")
        return image


class InvestorVerificationResubmissionForm(forms.ModelForm):
    class Meta:
        model = Investor
        fields = ["identity_document_type", "identity_number", "identity_document"]
        labels = {
            "identity_document_type": "Identity document (PAN or Aadhaar)",
            "identity_number": "PAN or Aadhaar number",
            "identity_document": "Updated document image",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["identity_document"].required = True

    def clean_identity_number(self):
        value = self.cleaned_data["identity_number"].strip().upper().replace(" ", "")
        document_type = self.cleaned_data.get("identity_document_type")
        if document_type == "aadhaar" and (not value.isdigit() or len(value) != 12):
            raise forms.ValidationError("Enter a valid 12 digit Aadhaar number.")
        if document_type == "pan" and (
            len(value) != 10
            or not value[:5].isalpha()
            or not value[5:9].isdigit()
            or not value[9].isalpha()
        ):
            raise forms.ValidationError("Enter a valid 10 character PAN number.")
        return value

    def clean_identity_document(self):
        image = self.cleaned_data.get("identity_document")
        if image and image.size > 5 * 1024 * 1024:
            raise forms.ValidationError("The document image must be 5 MB or smaller.")
        return image


class BuyerVerificationResubmissionForm(forms.ModelForm):
    class Meta:
        model = BuyerProfile
        fields = ["identity_document_type", "identity_document_number", "identity_document"]
        labels = {
            "identity_document_type": "Identity document type",
            "identity_document_number": "ID or business registration number",
            "identity_document": "Updated document image or PDF",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["identity_document"].required = True
        self.fields["identity_document_number"].required = True

    def clean_identity_document_number(self):
        value = self.cleaned_data["identity_document_number"].strip().upper().replace(" ", "")
        document_type = self.cleaned_data.get("identity_document_type")
        if document_type == "aadhaar" and (not value.isdigit() or len(value) != 12):
            raise forms.ValidationError("Enter a valid 12 digit Aadhaar number.")
        if document_type == "pan" and (
            len(value) != 10
            or not value[:5].isalpha()
            or not value[5:9].isdigit()
            or not value[9].isalpha()
        ):
            raise forms.ValidationError("Enter a valid 10 character PAN number.")
        if document_type == "business" and len(value) < 6:
            raise forms.ValidationError("Enter the registration number shown on the business document.")
        return value

    def clean_identity_document(self):
        document = self.cleaned_data["identity_document"]
        if not document:
            return document
        extension = Path(document.name).suffix.casefold()
        if extension not in {".jpg", ".jpeg", ".png", ".pdf"}:
            raise forms.ValidationError("Upload a JPG, PNG, or PDF document.")
        if document.size > 5 * 1024 * 1024:
            raise forms.ValidationError("The document must be 5 MB or smaller.")
        return document

    def clean(self):
        cleaned = super().clean()
        document_type = cleaned.get("identity_document_type")
        if self.instance.buyer_type == "business" and document_type != "business":
            self.add_error("identity_document_type", "Business accounts must submit a business registration document.")
        if self.instance.buyer_type == "individual" and document_type == "business":
            self.add_error("identity_document_type", "Choose Aadhaar or PAN for an individual account.")
        return cleaned


class BuyerRequirementForm(forms.ModelForm):
    class Meta:
        model = BuyerRequirement
        fields = ["crop_name", "variety", "quantity_kg", "target_price_per_kg", "delivery_date", "delivery_location", "district", "state", "details", "open_bidding", "bidding_start", "bidding_deadline"]
        widgets = {
            "delivery_date": forms.DateInput(attrs={"type": "date"}),
            "bidding_start": forms.DateTimeInput(attrs={"type": "datetime-local"}),
            "bidding_deadline": forms.DateTimeInput(attrs={"type": "datetime-local"}),
        }
        help_texts = {
            "open_bidding": "Let all signed-in farmers and investors see and compete with lower offers.",
            "bidding_start": "Enter auction times in India Standard Time (IST). Homepage announcements appear automatically for scheduled rice auctions.",
            "bidding_deadline": "Enter the closing time in India Standard Time (IST).",
        }
        labels = {"quantity_kg": "Quantity needed (kg)", "target_price_per_kg": "Target price (INR per kg)", "details": "Quality, packaging, or other details"}

    def clean_delivery_date(self):
        value = self.cleaned_data["delivery_date"]
        from django.utils import timezone
        if value < timezone.localdate():
            raise forms.ValidationError("Choose today or a future delivery date.")
        return value

    def clean_quantity_kg(self):
        value = self.cleaned_data["quantity_kg"]
        if value <= 0:
            raise forms.ValidationError("Quantity must be greater than zero.")
        return value

    def clean_target_price_per_kg(self):
        value = self.cleaned_data["target_price_per_kg"]
        if value <= 0:
            raise forms.ValidationError("Target price must be greater than zero.")
        return value

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("open_bidding"):
            start = cleaned.get("bidding_start")
            deadline = cleaned.get("bidding_deadline")
            from django.utils import timezone
            if not start:
                self.add_error("bidding_start", "Set when the open bidding period should start.")
            elif start <= timezone.now():
                self.add_error("bidding_start", "The auction start must be in the future.")
            if not deadline:
                self.add_error("bidding_deadline", "Set a closing date and time for the open bidding period.")
            elif start and deadline <= start:
                self.add_error("bidding_deadline", "The auction must close after it starts.")
        else:
            cleaned["bidding_start"] = None
            cleaned["bidding_deadline"] = None
        return cleaned


class BuyerAuctionScheduleForm(forms.Form):
    bidding_start = forms.DateTimeField(
        required=False,
        label="New start time (IST)",
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}),
    )
    bidding_deadline = forms.DateTimeField(
        label="New closing time (IST)",
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}),
    )


class CropSaleAuctionForm(forms.ModelForm):
    crop = forms.ModelChoiceField(queryset=Crop.objects.none(), label="Crop and farm")

    class Meta:
        model = CropSaleAuction
        fields = [
            "crop", "quantity_kg", "starting_price_per_kg",
            "minimum_increment_per_kg", "bidding_start",
            "bidding_deadline", "delivery_date",
        ]
        widgets = {
            "bidding_start": forms.DateTimeInput(attrs={"type": "datetime-local"}),
            "bidding_deadline": forms.DateTimeInput(attrs={"type": "datetime-local"}),
            "delivery_date": forms.DateInput(attrs={"type": "date"}),
        }
        labels = {
            "quantity_kg": "Quantity for sale (kg)",
            "starting_price_per_kg": "Starting price (INR per kg)",
            "minimum_increment_per_kg": "Minimum bid increase (INR per kg)",
            "bidding_start": "Auction starts (IST)",
            "bidding_deadline": "Auction closes (IST)",
            "delivery_date": "Ready for delivery by",
        }
        help_texts = {
            "starting_price_per_kg": "Buyers place successively higher bids from this price.",
            "minimum_increment_per_kg": "Each new bid must be at least this much higher than the current top bid.",
            "bidding_start": "All times use India Standard Time.",
            "bidding_deadline": "Bidding extends by two minutes if a bid arrives in the final two minutes.",
        }

    def __init__(self, *args, eligible_crops=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["crop"].queryset = (
            eligible_crops if eligible_crops is not None else Crop.objects.none()
        )

    def clean(self):
        cleaned = super().clean()
        crop = cleaned.get("crop")
        quantity = cleaned.get("quantity_kg")
        starting_price = cleaned.get("starting_price_per_kg")
        increment = cleaned.get("minimum_increment_per_kg")
        start = cleaned.get("bidding_start")
        deadline = cleaned.get("bidding_deadline")
        delivery_date = cleaned.get("delivery_date")
        from django.utils import timezone
        if crop and quantity and quantity > crop.expected_quantity * 100:
            self.add_error("quantity_kg", "Quantity cannot exceed this crop's recorded expected harvest.")
        if starting_price is not None and starting_price <= 0:
            self.add_error("starting_price_per_kg", "Starting price must be greater than zero.")
        if increment is not None and increment <= 0:
            self.add_error("minimum_increment_per_kg", "Minimum increment must be greater than zero.")
        if start and start <= timezone.now():
            self.add_error("bidding_start", "Choose a future start time.")
        if start and deadline and deadline <= start:
            self.add_error("bidding_deadline", "Closing time must be after the start time.")
        if crop and delivery_date and delivery_date < crop.expected_harvest_date:
            self.add_error("delivery_date", "Delivery cannot be scheduled before the expected harvest.")
        return cleaned


class CropAuctionRevisionForm(forms.Form):
    quantity_kg = forms.DecimalField(min_value=0.01, decimal_places=2, max_digits=12, label="Quantity you can supply (kg)")
    price_per_kg = forms.DecimalField(min_value=0.01, decimal_places=2, max_digits=10, label="Your new price (INR per kg)")
    message = forms.CharField(required=False, max_length=1000, widget=forms.Textarea(attrs={"rows": 2}), label="Message")


class CropBidForm(forms.ModelForm):
    crop = forms.ModelChoiceField(
        queryset=Crop.objects.none(),
        label="Crop and farm you are offering",
    )

    class Meta:
        model = CropBid
        fields = ["crop", "quantity_kg", "price_per_kg", "message"]
        labels = {"quantity_kg": "Quantity you can supply (kg)", "price_per_kg": "Your price (₹ per kg)", "message": "Message to buyer"}

    def __init__(self, *args, requirement=None, eligible_crops=None, **kwargs):
        self.requirement = requirement
        super().__init__(*args, **kwargs)
        self.fields["crop"].queryset = eligible_crops if eligible_crops is not None else Crop.objects.none()

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("quantity_kg") is not None and cleaned["quantity_kg"] <= 0:
            self.add_error("quantity_kg", "Enter a quantity greater than zero.")
        if self.requirement and cleaned.get("quantity_kg") and cleaned["quantity_kg"] > self.requirement.quantity_kg:
            self.add_error("quantity_kg", "Your offer cannot exceed the buyer's requested quantity.")
        crop = cleaned.get("crop")
        if crop and cleaned.get("quantity_kg") and cleaned["quantity_kg"] > crop.expected_quantity * 100:
            self.add_error("quantity_kg", "Your offer cannot exceed the crop's recorded expected harvest quantity.")
        if cleaned.get("price_per_kg") is not None and cleaned["price_per_kg"] <= 0:
            self.add_error("price_per_kg", "Enter a price greater than zero.")
        return cleaned


class JointCropBidForm(forms.Form):
    crop = forms.ModelChoiceField(queryset=Crop.objects.none(), label="Crop covered by your confirmed partnership")
    quantity_kg = forms.DecimalField(min_value=0.01, decimal_places=2, max_digits=12, label="Quantity you can jointly supply (kg)")
    price_per_kg = forms.DecimalField(min_value=0.01, decimal_places=2, max_digits=10, label="Your joint offer (INR per kg)")
    message = forms.CharField(required=False, max_length=1000, widget=forms.Textarea(attrs={"rows": 2}), label="Message to buyer")

    def __init__(self, *args, eligible_crops=None, requirement=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["crop"].queryset = eligible_crops if eligible_crops is not None else Crop.objects.none()
        self.requirement = requirement

    def clean(self):
        cleaned = super().clean()
        crop = cleaned.get("crop")
        quantity = cleaned.get("quantity_kg")
        if crop and quantity and quantity > crop.expected_quantity * 100:
            self.add_error("quantity_kg", "The offer cannot exceed the crop's recorded expected harvest quantity.")
        if self.requirement and quantity and quantity > self.requirement.quantity_kg:
            self.add_error("quantity_kg", "The offer cannot exceed the buyer's requested quantity.")
        return cleaned


class InvestmentPaymentForm(forms.ModelForm):
    class Meta:
        model = InvestmentPayment
        fields = ["amount", "payment_date", "payment_method", "reference_number", "proof", "note"]
        widgets = {"payment_date": forms.DateInput(attrs={"type": "date"})}
        labels = {
            "amount": "Amount paid (INR)",
            "payment_date": "Date paid",
            "reference_number": "UPI / bank reference (if available)",
            "proof": "Receipt or payment proof (optional)",
            "note": "Note to the farmer",
        }

    def clean_amount(self):
        amount = self.cleaned_data["amount"]
        if amount <= 0:
            raise forms.ValidationError("Payment amount must be greater than zero.")
        return amount

    def clean_payment_date(self):
        value = self.cleaned_data["payment_date"]
        from django.utils import timezone
        if value > timezone.localdate():
            raise forms.ValidationError("Payment date cannot be in the future.")
        return value

    def clean_proof(self):
        upload = self.cleaned_data.get("proof")
        if upload and not upload.name.lower().endswith((".pdf", ".jpg", ".jpeg", ".png")):
            raise forms.ValidationError("Upload a PDF, JPG, or PNG receipt.")
        return upload


class CropInsurancePolicyForm(forms.ModelForm):
    class Meta:
        model = CropInsurancePolicy
        fields = [
            "crop", "provider", "policy_number", "coverage_amount", "premium_amount",
            "start_date", "end_date", "policy_document", "notes",
        ]
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
        }
        labels = {
            "crop": "Insured crop",
            "provider": "Insurance provider",
            "coverage_amount": "Coverage amount (INR)",
            "premium_amount": "Premium paid (INR)",
            "policy_document": "Policy document (optional)",
            "notes": "Coverage notes",
        }

    def __init__(self, *args, eligible_crops=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["crop"].queryset = eligible_crops if eligible_crops is not None else Crop.objects.none()
        self.fields["policy_document"].required = True

    def clean(self):
        cleaned = super().clean()
        coverage = cleaned.get("coverage_amount")
        premium = cleaned.get("premium_amount")
        start = cleaned.get("start_date")
        end = cleaned.get("end_date")
        if coverage is not None and coverage <= 0:
            self.add_error("coverage_amount", "Coverage amount must be greater than zero.")
        if premium is not None and premium <= 0:
            self.add_error("premium_amount", "Premium must be greater than zero.")
        if start and end and end <= start:
            self.add_error("end_date", "Policy end date must be after its start date.")
        return cleaned

    def clean_policy_document(self):
        upload = self.cleaned_data.get("policy_document")
        if upload and not upload.name.lower().endswith((".pdf", ".jpg", ".jpeg", ".png")):
            raise forms.ValidationError("Upload a PDF, JPG, or PNG policy document.")
        return upload


class SempulamInsuranceApplicationForm(forms.ModelForm):
    class Meta:
        model = SempulamInsuranceApplication
        fields = ["crop", "notes"]
        widgets = {"notes": forms.Textarea(attrs={"rows": 3})}
        labels = {
            "crop": "Crop and land to assess",
            "notes": "Describe any land-specific risks or damage you want assessed",
        }

    def __init__(self, *args, eligible_crops=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["crop"].queryset = eligible_crops if eligible_crops is not None else Crop.objects.none()

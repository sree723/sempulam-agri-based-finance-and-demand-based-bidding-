from django.contrib import admin
from django.utils import timezone
from .models import (
    Farmer, Land, Crop, BuyerProfile, BuyerRequirement, CropBid,
    InvestmentPayment, CropInsurancePolicy, SempulamInsuranceApplication,
)

admin.site.register(Farmer)
admin.site.register(Land)
admin.site.register(Crop)

@admin.register(BuyerProfile)
class BuyerProfileAdmin(admin.ModelAdmin):
    list_display = ("name", "business_name", "buyer_type", "email", "phone", "created_at")
    search_fields = ("name", "business_name", "email", "phone")


@admin.register(BuyerRequirement)
class BuyerRequirementAdmin(admin.ModelAdmin):
    list_display = ("crop_name", "buyer", "quantity_kg", "target_price_per_kg", "open_bidding", "bidding_start", "bidding_deadline", "delivery_date", "state", "status")
    list_filter = ("status", "state", "created_at")
    search_fields = ("crop_name", "buyer__name", "buyer__business_name", "delivery_location")
    list_editable = ("status",)


@admin.register(CropBid)
class CropBidAdmin(admin.ModelAdmin):
    list_display = ("requirement", "farmer", "investor", "crop", "quantity_kg", "price_per_kg", "status", "created_at")
    list_filter = ("status", "created_at")
    search_fields = ("requirement__crop_name", "farmer__name", "investor__name", "crop__crop_name")


@admin.register(InvestmentPayment)
class InvestmentPaymentAdmin(admin.ModelAdmin):
    list_display = ("investment_request", "amount", "payment_date", "payment_method", "status", "created_at")
    list_filter = ("status", "payment_method", "created_at")
    search_fields = ("investment_request__investor__name", "investment_request__crop__crop_name", "reference_number")
    readonly_fields = ("status", "reviewed_at")


@admin.register(CropInsurancePolicy)
class CropInsurancePolicyAdmin(admin.ModelAdmin):
    list_display = ("provider", "crop", "policy_number", "coverage_amount", "end_date", "status")
    list_filter = ("status", "provider", "end_date")
    search_fields = ("provider", "policy_number", "crop__crop_name", "crop__land__farmer__name")
    list_editable = ("status",)

    def save_model(self, request, obj, form, change):
        if obj.status == "verified":
            obj.verified_at = obj.verified_at or timezone.now()
        else:
            obj.verified_at = None
        super().save_model(request, obj, form, change)


@admin.register(SempulamInsuranceApplication)
class SempulamInsuranceApplicationAdmin(admin.ModelAdmin):
    list_display = ("farmer", "crop", "proposed_premium", "status", "created_at")
    list_filter = ("status", "created_at")
    search_fields = ("farmer__name", "crop__crop_name", "crop__land__location")
    readonly_fields = ("proposed_premium", "created_at")

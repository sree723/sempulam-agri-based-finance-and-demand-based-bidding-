from django.urls import path
from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("api/price-forecast-trend/", views.crop_price_forecast_trend, name="crop_price_forecast_trend"),
    path("api/price-forecast/", views.crop_price_forecast, name="crop_price_forecast"),
    path("api/auctions/live/", views.live_auction_updates, name="live_auction_updates"),
    path("api/auction/<str:auction_kind>/<int:auction_id>/voice-turn/", views.auction_voice_turn, name="auction_voice_turn"),
    path("notifications/<int:notification_id>/read/", views.mark_notification_read, name="mark_notification_read"),
    path("buyer/register/", views.buyer_register, name="buyer_register"),
    path("buyer/login/", views.buyer_login, name="buyer_login"),
    path("buyer/dashboard/", views.buyer_dashboard, name="buyer_dashboard"),
    path("buyer/marketplace/", views.buyer_marketplace, name="buyer_marketplace"),
    path("buyer/marketplace/<int:requirement_id>/auction/", views.auction_room, name="auction_room"),
    path("crop-auctions/", views.seller_auction_marketplace, name="seller_auction_marketplace"),
    path("crop-auctions/<int:auction_id>/", views.seller_auction_room, name="seller_auction_room"),
    path("api/crop-auctions/<int:auction_id>/live/", views.seller_auction_live_updates, name="seller_auction_live_updates"),
    path("crop-auctions/<int:auction_id>/bid/", views.place_seller_auction_bid, name="place_seller_auction_bid"),
    path("crop-auctions/<int:auction_id>/agreement/", views.seller_auction_agreement, name="seller_auction_agreement"),
    path("farmer/crop-auction/<int:auction_id>/<str:action>/", views.review_investor_sale_auction, name="review_investor_sale_auction"),
    path("buyer/requirement/<int:requirement_id>/close/", views.close_buyer_requirement, name="close_buyer_requirement"),
    path("buyer/requirement/<int:requirement_id>/reschedule/", views.reschedule_buyer_auction, name="reschedule_buyer_auction"),
    path("buyer/bid/<int:bid_id>/<str:action>/", views.update_crop_bid, name="update_crop_bid"),
    path("buyer/crop-sale/<int:bid_id>/agreement/", views.crop_sale_agreement, name="crop_sale_agreement"),
    path("buyer/bid/<int:bid_id>/revise/", views.revise_open_crop_bid, name="revise_open_crop_bid"),
    path("farmer/buyer-request/<int:requirement_id>/bid/", views.submit_crop_bid, name="submit_crop_bid"),
    path("investor/buyer-request/<int:requirement_id>/bid/", views.submit_joint_crop_bid, name="submit_joint_crop_bid"),
    path("farmer/joint-crop-bid/<int:bid_id>/<str:action>/", views.review_joint_crop_bid, name="review_joint_crop_bid"),
    path("investor/agreement/<int:request_id>/payment/", views.submit_investment_payment, name="submit_investment_payment"),
    path("farmer/payment/<int:payment_id>/<str:action>/", views.review_investment_payment, name="review_investment_payment"),
    path("farmer/crop-insurance/", views.submit_crop_insurance_policy, name="submit_crop_insurance_policy"),
    path("farmer/sempulam-insurance/apply/", views.apply_sempulam_crop_insurance, name="apply_sempulam_crop_insurance"),
    path("farmer/sempulam-insurance/<int:application_id>/agreement/", views.download_sempulam_insurance_agreement, name="download_sempulam_insurance_agreement"),
    path("staff-portal/insurance/<int:policy_id>/<str:action>/", views.review_crop_insurance_policy, name="review_crop_insurance_policy"),
    path("staff-portal/login/", views.staff_portal_login, name="staff_portal_login"),
    path("staff-portal/", views.staff_portal, name="staff_portal"),
    path("staff-portal/accounts/<str:role>/<int:profile_id>/document/", views.staff_account_document, name="staff_account_document"),
    path("staff-portal/accounts/<str:role>/<int:profile_id>/<str:action>/", views.review_account_verification, name="review_account_verification"),
    path("account/verification/update/", views.account_verification_update, name="account_verification_update"),
    path("staff-portal/buyer-request/<int:requirement_id>/<str:action>/", views.review_buyer_requirement, name="review_buyer_requirement"),
    path("staff-portal/crop-auction/<int:auction_id>/<str:action>/", views.review_seller_auction, name="review_seller_auction"),

    path(
        "register/",
        views.register_farmer,
        name="register_farmer"
    ),

    path(
        "register/land/<int:farmer_id>/",
        views.register_land,
        name="register_land"
    ),

    path(
        "farmer/land/<int:land_id>/document/",
        views.view_land_document,
        name="view_land_document"
    ),
    path(
        "farmer/land/<int:land_id>/tenure/",
        views.update_land_tenure,
        name="update_land_tenure"
    ),

    path(
        "farmer-login/",
        views.farmer_login,
        name="farmer_login"
    ),

    path(
        "farmer-dashboard/",
        views.farmer_dashboard,
        name="farmer_dashboard"
    ),
    
path(
    "add-crop/<int:land_id>/",
    views.add_crop,
    name="add_crop"
),
path(
    "farmer/crop/<int:crop_id>/edit/",
    views.edit_crop,
    name="edit_crop"
),
path(
    "register/crop/<int:land_id>/",
    views.register_crop,
    name="register_crop"
),
path(
    "investor-register/",
    views.investor_register,
    name="investor_register"
),
path(
    "investor-login/",
    views.investor_login,
    name="investor_login"
),
path(
    "investor-dashboard/",
    views.investor_dashboard,
    name="investor_dashboard"
),
path(
    "investment-opportunity/<int:crop_id>/",
    views.investment_opportunity,
    name="investment_opportunity"
),
path(
    "send-investment-request/<int:crop_id>/",
    views.send_investment_request,
    name="send_investment_request"
),
path(
    "farmer/investment-requests/",
    views.farmer_investment_requests,
    name="farmer_investment_requests"
),

path(
    "farmer/investment-request/<int:request_id>/<str:action>/",
    views.update_investment_request,
    name="update_investment_request"
),
path(
    "logout/",
    views.user_logout,
    name="user_logout"
),
path(
    "investor/counter-offer/<int:request_id>/<str:action>/",
    views.respond_to_counter_offer,
    name="respond_to_counter_offer",
),
path(
    "investor/agreement/<int:request_id>/<str:action>/",
    views.confirm_investment_agreement,
    name="confirm_investment_agreement",
),
path(
    "investment-agreement/<int:request_id>/",
    views.agreement_document,
    name="agreement_document",
),
]

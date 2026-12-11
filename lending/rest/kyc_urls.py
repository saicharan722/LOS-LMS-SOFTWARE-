from django.urls import path

from .kyc import KYCStatus, KYCHistory, PANVerify

urlpatterns = [
    path("pan/verify/", PANVerify.as_view(), name="kyc-pan-verify"),
    path("status/", KYCStatus.as_view(), name="kyc-status"),
    path("history/", KYCHistory.as_view(), name="kyc-history"),
]
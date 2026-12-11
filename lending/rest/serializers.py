import re
from rest_framework import serializers


class LoginInput(serializers.Serializer):
    email = serializers.EmailField(max_length=254)
    password = serializers.CharField(
        max_length=200, trim_whitespace=False, write_only=True
    )
    role = serializers.CharField(required=False, allow_blank=True, max_length=40)
    institution_code = serializers.CharField(required=False, allow_blank=True, max_length=40)
    employee_id = serializers.CharField(required=False, allow_blank=True, max_length=80)


class RegistrationInput(LoginInput):
    name = serializers.CharField(min_length=2, max_length=80)
    confirm_password = serializers.CharField(
        max_length=200, required=False, write_only=True, trim_whitespace=False
    )
    role = serializers.CharField(required=False, default="customer", max_length=40)
    invitation_token = serializers.CharField(required=False, allow_blank=True, max_length=128)
    institution_code = serializers.CharField(required=False, allow_blank=True, max_length=40)
    employee_id = serializers.CharField(required=False, allow_blank=True, max_length=80)
    mobile = serializers.CharField(required=False, allow_blank=True, max_length=24)
    pan = serializers.CharField(required=False, allow_blank=True, max_length=24)
    pan_verification_token = serializers.UUIDField(required=False)
    date_of_birth = serializers.DateField(required=False)
    address = serializers.CharField(required=False, allow_blank=True, max_length=500)
    customer_type = serializers.ChoiceField(
        choices=["Individual", "Business"], required=False
    )

    def validate_pan(self, value):
        normalized = re.sub(r"\s+", "", value).upper()
        if normalized and not re.fullmatch(r"[A-Z]{5}\d{4}[A-Z]", normalized):
            raise serializers.ValidationError("Enter a valid PAN number.")
        return normalized


class OtpInput(serializers.Serializer):
    challenge = serializers.UUIDField()
    code = serializers.RegexField(r"^\d{6}$")
    role = serializers.CharField(required=False, allow_blank=True, max_length=40)


class PanCheckInput(serializers.Serializer):
    pan_number = serializers.CharField(min_length=10, max_length=24)
    email = serializers.EmailField(max_length=254)

    def validate_pan_number(self, value):
        normalized = re.sub(r"\s+", "", value).upper()
        if not re.fullmatch(r"[A-Z]{5}\d{4}[A-Z]", normalized):
            raise serializers.ValidationError("Enter a valid PAN number.")
        return normalized


class PanVerifyInput(serializers.Serializer):
    challenge = serializers.UUIDField()
    code = serializers.RegexField(r"^\d{6}$")


class PanReviewResolutionInput(serializers.Serializer):
    resolution = serializers.ChoiceField(choices=["account_recovery", "data_correction", "no_change"])
    resolution_note = serializers.CharField(min_length=10, max_length=2000)
    correction_token = serializers.UUIDField(required=False)
    new_pan_number = serializers.CharField(required=False, allow_blank=True, max_length=24)
    kyc_verified = serializers.BooleanField(required=False, default=False)

    def validate_new_pan_number(self, value):
        normalized = re.sub(r"\s+", "", value).upper()
        if normalized and not re.fullmatch(r"[A-Z]{5}\d{4}[A-Z]", normalized):
            raise serializers.ValidationError("Enter a valid PAN number.")
        return normalized

    def validate_resolution_note(self, value):
        if re.search(r"\b[A-Z]{5}\d{4}[A-Z]\b", value, re.IGNORECASE):
            raise serializers.ValidationError("Do not include PAN values in review notes.")
        return value


class ResetInput(LoginInput):
    recovery = serializers.CharField(min_length=20, max_length=128, write_only=True)
    confirm_password = serializers.CharField(
        max_length=200, required=False, write_only=True, trim_whitespace=False
    )


class LoanInput(serializers.Serializer):
    product = serializers.CharField(max_length=80)
    amount = serializers.IntegerField(min_value=1, max_value=1000000000)
    tenure = serializers.IntegerField(min_value=1, max_value=360)
    income = serializers.IntegerField(min_value=1, max_value=100000000)
    obligations = serializers.IntegerField(min_value=0, max_value=100000000, default=0)
    propertyValue = serializers.IntegerField(
        min_value=0, max_value=10000000000, default=0
    )
    employment = serializers.ChoiceField(
        choices=[
            "Salaried",
            "Self-employed",
            "Business owner",
            "Business",
            "Agriculture",
            "Transport Operator",
            "Company applicant",
            "Retired",
            "Other",
        ]
    )
    employer = serializers.CharField(min_length=2, max_length=120)
    purpose = serializers.CharField(max_length=1000, required=False, allow_blank=True)
    consent = serializers.BooleanField()
    applicant = serializers.CharField(required=False, allow_blank=True, max_length=80)
    fatherName = serializers.CharField(required=False, allow_blank=True, max_length=120)
    dateOfBirth = serializers.CharField(required=False, allow_blank=True, max_length=20)
    gender = serializers.CharField(required=False, allow_blank=True, max_length=20)
    maritalStatus = serializers.CharField(required=False, allow_blank=True, max_length=20)
    mobile = serializers.CharField(required=False, allow_blank=True, max_length=24)
    email = serializers.EmailField(required=False, allow_blank=True, max_length=254)
    alternateMobile = serializers.CharField(required=False, allow_blank=True, max_length=24)
    panNumber = serializers.CharField(required=False, allow_blank=True, max_length=10)
    residentialAddress = serializers.CharField(required=False, allow_blank=True, max_length=500)
    state = serializers.CharField(required=False, allow_blank=True, max_length=80)
    district = serializers.CharField(required=False, allow_blank=True, max_length=100)
    city = serializers.CharField(required=False, allow_blank=True, max_length=100)
    pincode = serializers.CharField(required=False, allow_blank=True, max_length=6)
    vehicleCondition = serializers.CharField(required=False, allow_blank=True, max_length=20)
    vehicleCategory = serializers.CharField(required=False, allow_blank=True, max_length=60)
    vehicleManufacturer = serializers.CharField(required=False, allow_blank=True, max_length=100)
    vehicleModel = serializers.CharField(required=False, allow_blank=True, max_length=100)
    vehicleVariant = serializers.CharField(required=False, allow_blank=True, max_length=100)
    vehicleRegistration = serializers.CharField(required=False, allow_blank=True, max_length=32)
    coApplicantRequired = serializers.CharField(required=False, allow_blank=True, max_length=10)
    guarantorRequired = serializers.CharField(required=False, allow_blank=True, max_length=10)

    def validate_panNumber(self, value):
        normalized = re.sub(r"\s+", "", value).upper()
        if normalized and not re.fullmatch(r"[A-Z]{5}\d{4}[A-Z]", normalized):
            raise serializers.ValidationError("Enter a valid PAN number.")
        return normalized


class TicketInput(serializers.Serializer):
    subject = serializers.CharField(min_length=3, max_length=120)
    category = serializers.CharField(max_length=60)
    description = serializers.CharField(min_length=5, max_length=3000)


class UploadInput(serializers.Serializer):
    app = serializers.CharField(max_length=80)
    category = serializers.CharField(max_length=60)
    file = serializers.FileField()
    replace = serializers.CharField(required=False, allow_blank=True, max_length=80)

    def validate_file(self, v):
        if v.size > 3 * 1024 * 1024:
            raise serializers.ValidationError("Choose a file under 3 MB.")
        return v


class DemoRoleInput(serializers.Serializer):
    role = serializers.ChoiceField(
        choices=[
            "Customer",
            "Loan Officer",
            "Credit Manager",
            "Finance Manager",
            "Administrator",
        ]
    )


def clean(cls, data):
    s = cls(data=data)
    s.is_valid(raise_exception=True)
    return dict(s.validated_data)

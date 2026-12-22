import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models


class Workspace(models.Model):
    """A tenant aggregate, serialized by SELECT FOR UPDATE for atomic workflows."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    demo = models.BooleanField(default=False, db_index=True)
    data = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)


class LoanApplicationVerification(models.Model):
    STATUSES = [
        ("pending", "Pending email verification"),
        ("delivery_failed", "OTP delivery failed"),
        ("expired", "Verification expired"),
        ("failed", "Verification failed"),
        ("submitted", "Submitted"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    actor = models.CharField(max_length=80)
    submission_id = models.UUIDField(default=uuid.uuid4)
    mobile = models.CharField(max_length=24)
    email = models.EmailField(max_length=254, blank=True, default="")
    payload_ciphertext = models.TextField(blank=True)
    otp_hash = models.CharField(max_length=64, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    status = models.CharField(max_length=20, choices=STATUSES, default="pending")
    expires_at = models.DateTimeField()
    last_sent_at = models.DateTimeField(null=True, blank=True)
    application_reference = models.CharField(max_length=32, blank=True)
    confirmation_email_pending = models.BooleanField(default=False)
    confirmation_email_sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["workspace", "actor", "submission_id"],
                name="app_verify_submission_unique",
            ),
            models.UniqueConstraint(
                fields=["workspace", "actor"],
                condition=models.Q(status__in=["pending", "delivery_failed"]),
                name="app_verify_one_pending_per_actor",
            ),
        ]
        indexes = [
            models.Index(
                fields=["workspace", "actor", "status"],
                name="app_verify_owner_status",
            )
        ]


class CustomerEmailNotification(models.Model):
    EVENT_TYPES = [
        ("application_approved", "Loan application approved"),
        ("document_verified", "Loan document verified"),
        ("loan_disbursed", "Loan disbursed"),
        ("emi_payment", "EMI payment received"),
    ]
    STATUSES = [
        ("pending", "Pending"),
        ("sending", "Sending"),
        ("sent", "Sent"),
        ("failed", "Failed"),
    ]

    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    event_key = models.CharField(max_length=180, unique=True)
    event_type = models.CharField(max_length=32, choices=EVENT_TYPES)
    recipient_actor = models.CharField(max_length=80)
    recipient = models.EmailField(blank=True)
    subject = models.CharField(max_length=200)
    template_name = models.CharField(max_length=60)
    context = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=12, choices=STATUSES, default="pending")
    attempts = models.PositiveSmallIntegerField(default=0)
    last_error = models.CharField(max_length=80, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(
                fields=["status", "created_at"],
                name="customer_email_status_created",
            )
        ]


class LoanContactVerification(models.Model):
    CHANNELS = [("sms", "SMS"), ("email", "Email")]
    PROVIDERS = [("twilio", "Twilio Verify"), ("development", "Development email simulation")]
    STATUSES = [
        ("pending", "Pending"),
        ("verified", "Verified"),
        ("expired", "Expired"),
        ("failed", "Failed"),
    ]

    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    actor = models.CharField(max_length=80)
    channel = models.CharField(max_length=8, choices=CHANNELS)
    identifier = models.CharField(max_length=254)
    provider = models.CharField(max_length=16, choices=PROVIDERS, default="twilio")
    status = models.CharField(max_length=12, choices=STATUSES, default="pending")
    otp_hash = models.CharField(max_length=64, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    last_sent_at = models.DateTimeField(null=True, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["workspace", "actor", "channel"],
                name="lcverify_owner_channel",
            )
        ]
        indexes = [
            models.Index(
                fields=["workspace", "actor", "channel", "status"],
                name="lcverify_status_idx",
            )
        ]


class GeoState(models.Model):
    code = models.CharField(max_length=8, unique=True)
    name = models.CharField(max_length=100, unique=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]


class GeoDistrict(models.Model):
    state = models.ForeignKey(
        GeoState, on_delete=models.PROTECT, related_name="districts"
    )
    name = models.CharField(max_length=120)
    priority = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["state", "name"], name="geo_district_state_name_unique")
        ]


class GeoCity(models.Model):
    district = models.ForeignKey(
        GeoDistrict, on_delete=models.PROTECT, related_name="cities"
    )
    name = models.CharField(max_length=120)
    aliases = models.JSONField(default=list, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["district", "name"], name="geo_city_district_name_unique")
        ]


class Branch(models.Model):
    OUTLET_TYPES = [
        ("Showroom", "Showroom"),
        ("Workshop", "Workshop"),
        ("True Value", "True Value"),
        ("Driving School", "Driving School"),
    ]
    OPERATIONAL_STATUSES = [
        ("Active", "Active"),
        ("Inactive", "Inactive"),
        ("Temporarily Closed", "Temporarily Closed"),
        ("Under Verification", "Under Verification"),
    ]

    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="branches")
    external_id = models.CharField(max_length=128)
    dedupe_key = models.CharField(max_length=64)
    branch_code = models.CharField(max_length=80, blank=True)
    branch_name = models.CharField(max_length=200)
    outlet_type = models.CharField(max_length=24, choices=OUTLET_TYPES)
    state = models.CharField(max_length=80, blank=True)
    district = models.CharField(max_length=100, blank=True)
    city = models.CharField(max_length=100, blank=True)
    state_geo = models.ForeignKey(
        GeoState,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="outlets",
    )
    district_geo = models.ForeignKey(
        GeoDistrict,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="outlets",
    )
    city_geo = models.ForeignKey(
        GeoCity,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="outlets",
    )
    location = models.CharField(max_length=200, blank=True)
    address = models.TextField(blank=True)
    pincode = models.CharField(max_length=12, blank=True)
    contact_number = models.CharField(max_length=40, blank=True)
    email = models.EmailField(blank=True)
    working_hours = models.CharField(max_length=120, blank=True)
    official_page_url = models.URLField(max_length=500, blank=True)
    google_maps_url = models.URLField(max_length=500, blank=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    regional_manager = models.CharField(max_length=80, blank=True)
    branch_manager = models.CharField(max_length=80, blank=True)
    branch_manager_disbursement_limit = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    acting_manager = models.CharField(max_length=80, blank=True)
    region = models.CharField(max_length=100, blank=True)
    operational_status = models.CharField(
        max_length=24, choices=OPERATIONAL_STATUSES, default="Under Verification"
    )
    lending_enabled = models.BooleanField(default=False)
    verified = models.BooleanField(default=False)
    verification_flags = models.JSONField(default=list, blank=True)
    source_url = models.URLField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["workspace", "external_id"], name="branch_external_unique"
            ),
            models.UniqueConstraint(
                fields=["workspace", "dedupe_key"], name="branch_dedupe_unique"
            ),
            models.UniqueConstraint(
                fields=["workspace", "branch_manager"],
                condition=~models.Q(branch_manager=""),
                name="branch_primary_manager_unique",
            ),
            models.UniqueConstraint(
                fields=["workspace", "acting_manager"],
                condition=~models.Q(acting_manager=""),
                name="branch_acting_manager_unique",
            ),
        ]
        indexes = [
            models.Index(fields=["workspace", "state", "city"], name="branch_geo_lookup"),
            models.Index(fields=["workspace", "state_geo", "district_geo", "city_geo"], name="branch_geo_fkey_lookup"),
            models.Index(fields=["workspace", "outlet_type"], name="branch_type_lookup"),
            models.Index(fields=["workspace", "operational_status"], name="branch_status_lookup"),
        ]
        ordering = ["state", "city", "branch_name"]


class BranchDirectoryImport(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    uploaded_by = models.CharField(max_length=80)
    file_name = models.CharField(max_length=255)
    file_sha256 = models.CharField(max_length=64)
    applied = models.BooleanField(default=False)
    total_records = models.PositiveIntegerField(default=0)
    created_records = models.PositiveIntegerField(default=0)
    updated_records = models.PositiveIntegerField(default=0)
    unchanged_records = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class BranchDirectoryAudit(models.Model):
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="audit_events")
    actor = models.CharField(max_length=80)
    action = models.CharField(max_length=40)
    changes = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class Membership(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="lending_membership",
    )
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    actor = models.CharField(max_length=80, db_index=True)
    recovery_hash = models.CharField(max_length=128)
    failures = models.PositiveSmallIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)
    session_version = models.PositiveIntegerField(default=1)


class PanIdentity(models.Model):
    pan_digest = models.CharField(max_length=64, unique=True)
    membership = models.OneToOneField(
        Membership,
        on_delete=models.PROTECT,
        related_name="pan_identity",
        null=True,
        blank=True,
    )
    sales_lead = models.OneToOneField(
        "SalesLead",
        on_delete=models.PROTECT,
        related_name="pan_identity",
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(membership__isnull=False, sales_lead__isnull=True)
                    | models.Q(membership__isnull=True, sales_lead__isnull=False)
                ),
                name="pan_identity_exactly_one_owner",
            )
        ]


class PanCheckChallenge(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    pan_digest = models.CharField(max_length=64)
    email = models.EmailField()
    digest = models.CharField(max_length=128)
    expires = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    verified_at = models.DateTimeField(null=True, blank=True)
    used_at = models.DateTimeField(null=True, blank=True)


class PanDuplicateReview(models.Model):
    STATUS_CHOICES = [("pending", "Pending"), ("resolved", "Resolved")]
    RESOLUTION_CHOICES = [
        ("account_recovery", "Account recovery"),
        ("data_correction", "Data correction"),
        ("no_change", "No change"),
    ]

    customer = models.ForeignKey(
        Membership,
        on_delete=models.PROTECT,
        related_name="pan_duplicate_reviews",
        null=True,
        blank=True,
    )
    sales_lead = models.ForeignKey(
        "SalesLead",
        on_delete=models.PROTECT,
        related_name="pan_duplicate_reviews",
        null=True,
        blank=True,
    )
    raised_by = models.ForeignKey(
        Membership, on_delete=models.PROTECT, related_name="pan_reviews_raised"
    )
    reviewed_by = models.ForeignKey(
        Membership,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="pan_reviews_resolved",
    )
    reason = models.TextField()
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="pending")
    resolution = models.CharField(max_length=24, choices=RESOLUTION_CHOICES, blank=True)
    resolution_note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["customer"],
                condition=models.Q(status="pending", customer__isnull=False),
                name="pan_review_one_pending_per_customer",
            ),
            models.UniqueConstraint(
                fields=["sales_lead"],
                condition=models.Q(status="pending", sales_lead__isnull=False),
                name="pan_review_one_pending_per_lead",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(customer__isnull=False, sales_lead__isnull=True)
                    | models.Q(customer__isnull=True, sales_lead__isnull=False)
                ),
                name="pan_review_exactly_one_target",
            ),
        ]


class PrivateDocument(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    reference = models.CharField(max_length=80)
    owner = models.CharField(max_length=80)
    filename = models.CharField(max_length=140)
    content_type = models.CharField(max_length=50)
    content = models.BinaryField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["workspace", "reference"], name="unique_private_document"
            )
        ]


class AuditEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    actor = models.CharField(max_length=80)
    action = models.CharField(max_length=80)
    target = models.CharField(max_length=100, blank=True)
    before_hash = models.CharField(max_length=64)
    after_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)


class Challenge(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    membership = models.ForeignKey(Membership, on_delete=models.CASCADE)
    digest = models.CharField(max_length=128)
    expires = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)


class PaymentOrder(models.Model):
    id = models.CharField(max_length=80, primary_key=True)
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    owner = models.CharField(max_length=80)
    loan = models.CharField(max_length=80)
    due = models.CharField(max_length=80)
    amount = models.PositiveIntegerField()
    principal = models.PositiveIntegerField()
    interest = models.PositiveIntegerField()
    balance_before = models.PositiveIntegerField()
    provider_payment = models.CharField(max_length=80, null=True, unique=True)
    receipt = models.CharField(max_length=80, blank=True)
    state = models.CharField(max_length=20, default="created")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["workspace", "loan", "due"], name="unique_due_instalment_order"
            )
        ]


class RazorpayWebhookEvent(models.Model):
    event_id = models.CharField(max_length=128, unique=True)
    event_name = models.CharField(max_length=80)
    payload_reference = models.CharField(max_length=100, blank=True)
    body_sha256 = models.CharField(max_length=64)
    signature_valid = models.BooleanField(default=True)
    processing_status = models.CharField(
        max_length=16,
        choices=[
            ("received", "Received"),
            ("processed", "Processed"),
            ("duplicate", "Duplicate"),
            ("failed", "Failed"),
        ],
        default="received",
    )
    error_message = models.CharField(max_length=200, blank=True)
    received_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-received_at"]
        indexes = [
            models.Index(
                fields=["event_name", "processing_status"],
                name="razorpay_event_lookup",
            )
        ]


class ApiGrant(models.Model):
    """A revocable device session. JWT claims never directly grant a workspace role."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    membership = models.ForeignKey(
        Membership, on_delete=models.CASCADE, related_name="api_grants"
    )
    refresh_digest = models.CharField(max_length=64, blank=True)
    session_version = models.PositiveIntegerField()
    expires = models.DateTimeField(db_index=True)
    revoked = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)


class AccessEvent(models.Model):
    workspace = models.ForeignKey(Workspace, null=True, on_delete=models.PROTECT)
    actor = models.CharField(max_length=100, blank=True)
    event = models.CharField(max_length=80)
    ip_address = models.GenericIPAddressField(null=True)
    session_reference = models.CharField(max_length=40, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)


class LegacyImport(models.Model):
    source = models.CharField(max_length=100, unique=True)
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    source_digest = models.CharField(max_length=64)
    imported_at = models.DateTimeField(auto_now_add=True)


class EmployeeInvitation(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    email = models.EmailField(db_index=True)
    role = models.CharField(max_length=40)
    institution_code = models.CharField(max_length=40, blank=True)
    token_hash = models.CharField(max_length=64, unique=True)
    invited_by = models.CharField(max_length=80)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["workspace","email","role"], name="employee_invitation_lookup")]


class FinanceRegistrationRequest(models.Model):
    DEPARTMENTS = [
        ("Finance Department", "Finance Department"),
        ("Accounts Department", "Accounts Department"),
        ("Treasury Department", "Treasury Department"),
        ("Internal Audit Department", "Internal Audit Department"),
        ("Compliance Department", "Compliance Department"),
    ]
    DESIGNATIONS = [
        ("CFO", "CFO"),
        ("Finance Manager", "Finance Manager"),
        ("Accounts Manager", "Accounts Manager"),
        ("Accounts Executive", "Accounts Executive"),
        ("Accounts Payable Executive", "Accounts Payable Executive"),
        ("Accounts Receivable Executive", "Accounts Receivable Executive"),
        ("Treasury Manager", "Treasury Manager"),
        ("Budget Manager", "Budget Manager"),
        ("Internal Auditor", "Internal Auditor"),
        ("Audit Manager", "Audit Manager"),
        ("Compliance Officer", "Compliance Officer"),
    ]
    STATUSES = [
        ("pending", "Pending approval"),
        ("approved", "Approved"),
        ("rejected", "Rejected"),
    ]
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    full_name = models.CharField(max_length=120)
    employee_id = models.CharField(max_length=80)
    email = models.EmailField()
    mobile = models.CharField(max_length=24)
    department = models.CharField(max_length=40, choices=DEPARTMENTS)
    designation = models.CharField(max_length=40, choices=DESIGNATIONS)
    branch = models.CharField(max_length=200)
    reporting_manager = models.CharField(max_length=120, blank=True)
    password_hash = models.CharField(max_length=128)
    recovery_hash = models.CharField(max_length=128)
    status = models.CharField(max_length=12, choices=STATUSES, default="pending")
    reviewed_by = models.CharField(max_length=80, blank=True)
    review_notes = models.TextField(blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["created_at", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["workspace", "email"],
                condition=models.Q(status="pending"),
                name="fda_pending_email_unique",
            ),
            models.UniqueConstraint(
                fields=["workspace", "employee_id"],
                condition=models.Q(status="pending"),
                name="fda_pending_employee_unique",
            ),
        ]
        indexes = [
            models.Index(
                fields=["workspace", "status", "created_at"],
                name="fda_registration_status",
            )
        ]


class FinanceRegistrationInvitation(models.Model):
    registration = models.ForeignKey(
        FinanceRegistrationRequest,
        on_delete=models.CASCADE,
        related_name="invitations",
    )
    issued_by = models.CharField(max_length=80)
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class FinanceEmployee(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    membership = models.OneToOneField(
        Membership, on_delete=models.PROTECT, related_name="finance_employee"
    )
    employee_id = models.CharField(max_length=80)
    email = models.EmailField()
    department = models.CharField(max_length=40)
    designation = models.CharField(max_length=40)
    branch = models.CharField(max_length=200, db_index=True)
    reporting_manager = models.CharField(max_length=120, blank=True)
    approved_by = models.CharField(max_length=80)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["workspace", "employee_id"],
                name="fda_employee_workspace_employee",
            ),
            models.UniqueConstraint(
                fields=["workspace", "email"],
                name="fda_employee_workspace_email",
            ),
        ]


class FinancePortalAuditEvent(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    actor = models.CharField(max_length=80)
    event = models.CharField(max_length=80)
    target = models.CharField(max_length=100, blank=True)
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-pk"]


class SalesLead(models.Model):
    STATUS_CHOICES = [
        ("new", "New Lead"),
        ("contacted", "Contacted"),
        ("interested", "Interested"),
        ("follow_up", "Follow-up Required"),
        ("documents_pending", "Documents Pending"),
        ("application_created", "Application Created"),
        ("not_interested", "Not Interested"),
        ("converted", "Converted"),
    ]
    VEHICLE_CHOICES = [
        ("new_car", "New Car"),
        ("used_car", "Used Car"),
        ("two_wheeler", "Two-Wheeler"),
        ("commercial_vehicle", "Commercial Vehicle"),
    ]
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    sales_officer = models.CharField(max_length=80, db_index=True)
    customer_profile = models.CharField(max_length=80, blank=True)
    name = models.CharField(max_length=120)
    date_of_birth = models.DateField(null=True, blank=True)
    mobile = models.CharField(max_length=24)
    email = models.EmailField(blank=True)
    pan_lookup = models.CharField(max_length=64, blank=True, db_index=True)
    pan_last4 = models.CharField(max_length=4, blank=True)
    aadhaar_last4 = models.CharField(max_length=4, blank=True)
    address = models.CharField(max_length=500, blank=True)
    employment_type = models.CharField(max_length=40, blank=True)
    employer = models.CharField(max_length=120, blank=True)
    monthly_income = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    employment_duration_months = models.PositiveSmallIntegerField(default=0)
    existing_obligations = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    vehicle_type = models.CharField(max_length=32, choices=VEHICLE_CHOICES)
    manufacturer = models.CharField(max_length=100, blank=True)
    vehicle_model = models.CharField(max_length=100, blank=True)
    variant = models.CharField(max_length=100, blank=True)
    vehicle_condition = models.CharField(max_length=8, choices=[("new", "New"), ("used", "Used")], default="new")
    vehicle_registration = models.CharField(max_length=32, blank=True)
    on_road_price = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    dealer = models.ForeignKey("AutoDealer", on_delete=models.SET_NULL, null=True, blank=True)
    dealer_name = models.CharField(max_length=160, blank=True)
    requested_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    down_payment = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    requested_tenure_months = models.PositiveSmallIntegerField(default=60)
    follow_up_at = models.DateTimeField(null=True, blank=True, db_index=True)
    status = models.CharField(max_length=24, choices=STATUS_CHOICES, default="new", db_index=True)
    interest_level = models.CharField(max_length=20, blank=True)
    notes = models.TextField(blank=True)
    application_reference = models.CharField(max_length=80, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        indexes = [
            models.Index(fields=["workspace", "sales_officer", "status"], name="sales_lead_owner_status"),
            models.Index(fields=["workspace", "follow_up_at"], name="sales_lead_followup"),
        ]


class SalesInteraction(models.Model):
    lead = models.ForeignKey(SalesLead, on_delete=models.CASCADE, related_name="interactions")
    actor = models.CharField(max_length=80)
    channel = models.CharField(max_length=16, choices=[("call", "Phone call"), ("email", "Email"), ("meeting", "Meeting"), ("note", "Note")])
    summary = models.CharField(max_length=2000)
    follow_up_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class SalesTarget(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    sales_officer = models.CharField(max_length=80, db_index=True)
    month = models.DateField()
    daily_target = models.PositiveSmallIntegerField(default=0)
    weekly_target = models.PositiveSmallIntegerField(default=0)
    monthly_target = models.PositiveSmallIntegerField(default=0)
    monthly_amount_target = models.DecimalField(max_digits=14, decimal_places=2, default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["workspace", "sales_officer", "month"], name="sales_target_unique_month")
        ]


class CollectionAssignment(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    account = models.ForeignKey("AutoLoanAccount", on_delete=models.PROTECT, related_name="collection_assignments")
    collection_officer = models.CharField(max_length=80)
    collection_manager = models.CharField(max_length=80)
    status = models.CharField(max_length=20, choices=[("active","Active"),("reassigned","Reassigned"),("closed","Closed")], default="active")
    assigned_at = models.DateTimeField(auto_now_add=True)
    reassigned_at = models.DateTimeField(null=True, blank=True)
    notes = models.CharField(max_length=2000, blank=True)

    class Meta:
        ordering = ["-assigned_at"]
        indexes = [
            models.Index(fields=["workspace", "collection_officer", "status"], name="collection_assignment_owner"),
        ]


class CollectionFollowUp(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    account = models.ForeignKey("AutoLoanAccount", on_delete=models.PROTECT, related_name="collection_followups")
    actor = models.CharField(max_length=80)
    channel = models.CharField(max_length=16, choices=[("call","Phone call"),("email","Email"),("visit","Field visit"),("sms","SMS"),("note","Note")])
    status = models.CharField(max_length=24, choices=[("pending","Pending"),("contacted","Contacted"),("promised","Payment Promised"),("received","Payment Received"),("no_response","No Response"),("required","Follow-up Required"),("escalated","Escalated")], default="pending")
    remarks = models.CharField(max_length=3000)
    promised_amount = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    promised_date = models.DateField(null=True, blank=True)
    next_follow_up_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class FieldVisit(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    account = models.ForeignKey("AutoLoanAccount", on_delete=models.PROTECT, related_name="field_visits")
    collection_officer = models.CharField(max_length=80)
    scheduled_at = models.DateTimeField()
    outcome = models.CharField(max_length=24, choices=[("pending","Pending"),("visited","Visited"),("promised","Payment Promised"),("no_response","No Response"),("rescheduled","Rescheduled"),("escalated","Escalated")], default="pending")
    remarks = models.CharField(max_length=3000, blank=True)
    evidence_reference = models.CharField(max_length=80, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-scheduled_at"]


class CollectionTarget(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    collection_officer = models.CharField(max_length=80, blank=True)
    branch = models.CharField(max_length=80, blank=True)
    period = models.CharField(max_length=10)
    period_start = models.DateField()
    daily_target = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    weekly_target = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    monthly_target = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    created_by = models.CharField(max_length=80)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["workspace", "period_start", "collection_officer"], name="collection_target_period")]


class CollectionEscalation(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    account = models.ForeignKey("AutoLoanAccount", on_delete=models.PROTECT, related_name="collection_escalations")
    raised_by = models.CharField(max_length=80)
    assigned_to = models.CharField(max_length=80, blank=True)
    reason = models.CharField(max_length=3000)
    status = models.CharField(max_length=20, choices=[("open","Open"),("under_review","Under Review"),("assigned","Assigned"),("resolved","Resolved"),("closed","Closed")], default="open")
    resolution = models.CharField(max_length=3000, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]


class BranchTarget(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    branch = models.CharField(max_length=80)
    period = models.CharField(max_length=12)
    period_start = models.DateField()
    daily_application_target = models.PositiveIntegerField(default=0)
    monthly_application_target = models.PositiveIntegerField(default=0)
    monthly_disbursement_target = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    monthly_sales_target = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    monthly_collection_target = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    monthly_recovery_target = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    set_by = models.CharField(max_length=80)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-period_start"]
        indexes = [models.Index(fields=["workspace", "branch", "period_start"], name="branch_target_lookup")]


class BranchEscalation(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    branch = models.CharField(max_length=80)
    raised_by = models.CharField(max_length=80)
    assigned_to = models.CharField(max_length=80, blank=True)
    category = models.CharField(max_length=32)
    reference = models.CharField(max_length=80, blank=True)
    reason = models.CharField(max_length=3000)
    status = models.CharField(max_length=20, choices=[("open","Open"),("under_review","Under Review"),("assigned","Assigned"),("resolved","Resolved"),("closed","Closed")], default="open")
    resolution = models.CharField(max_length=3000, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]


class BranchAttendance(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    branch = models.CharField(max_length=80)
    employee = models.CharField(max_length=80)
    attendance_date = models.DateField()
    status = models.CharField(max_length=20, choices=[("present","Present"),("absent","Absent"),("leave","Leave"),("half_day","Half day"),("remote","Remote")], default="present")
    check_in = models.TimeField(null=True, blank=True)
    check_out = models.TimeField(null=True, blank=True)
    remarks = models.CharField(max_length=1000, blank=True)
    recorded_by = models.CharField(max_length=80)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["workspace", "branch", "employee", "attendance_date"], name="branch_attendance_unique")]


class BranchOperation(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    branch = models.CharField(max_length=80)
    operation_date = models.DateField()
    operational_status = models.CharField(max_length=24, choices=[("open","Open"),("closed","Closed"),("temporarily_closed","Temporarily Closed"),("under_maintenance","Under Maintenance")], default="open")
    checklist = models.JSONField(default=list, blank=True)
    pending_tasks = models.CharField(max_length=3000, blank=True)
    issues = models.CharField(max_length=3000, blank=True)
    maintenance_request = models.CharField(max_length=3000, blank=True)
    recorded_by = models.CharField(max_length=80)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class BranchEmployeeRequest(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    branch = models.CharField(max_length=80)
    requested_by = models.CharField(max_length=80)
    employee = models.CharField(max_length=80, blank=True)
    request_type = models.CharField(max_length=24, choices=[("transfer","Transfer"),("allocation","New allocation"),("deactivation","Deactivate access"),("leave","Leave request")])
    reason = models.CharField(max_length=3000)
    status = models.CharField(max_length=20, choices=[("pending","Pending"),("approved","Approved"),("rejected","Rejected")], default="pending")
    resolution = models.CharField(max_length=3000, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


def auto_application_number():
    import secrets
    return "AUTO-" + secrets.token_hex(5).upper()


def auto_account_number():
    import secrets
    return "ALA-" + secrets.token_hex(6).upper()


class AutoDealer(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    code = models.CharField(max_length=60)
    name = models.CharField(max_length=160)
    status = models.CharField(max_length=16, choices=[("pending","Pending verification"),("verified","Verified"),("suspended","Suspended")], default="pending")
    address = models.CharField(max_length=500, blank=True)
    contact_name = models.CharField(max_length=120, blank=True)
    contact_email = models.EmailField(blank=True)
    contact_phone = models.CharField(max_length=24, blank=True)
    gstin = models.CharField(max_length=15, blank=True)
    bank_account_last4 = models.CharField(max_length=4, blank=True)
    commission_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    branch = models.CharField(max_length=80, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["workspace","code"], name="auto_dealer_workspace_code")]
        indexes = [models.Index(fields=["workspace","status"], name="lending_aut_workspa_2a79a2_idx")]


class AutoLoanProduct(models.Model):
    PRODUCT_TYPES = [
        ("new_car","New Car Loan"),("used_car","Used Car Loan"),("two_wheeler","Two-Wheeler Loan"),
        ("commercial_vehicle","Commercial Vehicle Loan"),("electric_vehicle","Electric Vehicle Loan"),
        ("taxi_cab","Taxi and Cab Loan"),("fleet","Fleet Finance"),("tractor","Tractor Loan"),
        ("construction_equipment","Construction Equipment Loan"),("loan_against_car","Loan Against Car"),
        ("used_vehicle_refinance","Used Vehicle Refinance"),("balance_transfer","Automobile Loan Balance Transfer"),
    ]
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    code = models.SlugField(max_length=60)
    name = models.CharField(max_length=120)
    product_type = models.CharField(max_length=32, choices=PRODUCT_TYPES)
    description = models.CharField(max_length=500, blank=True)
    minimum_amount = models.DecimalField(max_digits=14, decimal_places=2)
    maximum_amount = models.DecimalField(max_digits=14, decimal_places=2)
    interest_rate = models.DecimalField(max_digits=6, decimal_places=3)
    interest_type = models.CharField(max_length=10, choices=[("fixed","Fixed"),("floating","Floating")], default="fixed")
    minimum_tenure_months = models.PositiveSmallIntegerField()
    maximum_tenure_months = models.PositiveSmallIntegerField()
    processing_fee_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    down_payment_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    maximum_ltv_percent = models.DecimalField(max_digits=5, decimal_places=2, default=100)
    minimum_credit_score = models.PositiveSmallIntegerField(default=300)
    maximum_vehicle_age_years = models.PositiveSmallIntegerField(default=30)
    eligibility_criteria = models.JSONField(default=dict, blank=True)
    part_payment_rules = models.JSONField(default=dict, blank=True)
    required_documents = models.JSONField(default=list, blank=True)
    approval_hierarchy = models.JSONField(default=list, blank=True)
    foreclosure_charges = models.JSONField(default=dict, blank=True)
    active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["workspace","code"], name="auto_product_workspace_code"),
            models.CheckConstraint(condition=models.Q(maximum_amount__gte=models.F("minimum_amount")), name="auto_product_amount_range"),
            models.CheckConstraint(condition=models.Q(maximum_tenure_months__gte=models.F("minimum_tenure_months")), name="auto_product_tenure_range"),
        ]
        indexes = [models.Index(fields=["workspace","active","product_type"], name="lending_aut_workspa_09b369_idx")]


class AutoVehicle(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    owner = models.CharField(max_length=80, db_index=True)
    category = models.CharField(max_length=32, choices=[
        ("new_car","New Car Loan"),("used_car","Used Car Loan"),("two_wheeler","Two-Wheeler Loan"),
        ("commercial_vehicle","Commercial Vehicle Loan"),("electric_vehicle","Electric Vehicle Loan"),
        ("taxi_cab","Taxi and Cab Loan"),("fleet","Fleet Finance"),("tractor","Tractor Loan"),
        ("construction_equipment","Construction Equipment Loan"),("loan_against_car","Loan Against Car"),
        ("used_vehicle_refinance","Used Vehicle Refinance"),("balance_transfer","Automobile Loan Balance Transfer"),
    ])
    manufacturer = models.CharField(max_length=100)
    model = models.CharField(max_length=100)
    variant = models.CharField(max_length=100, blank=True)
    manufacturing_year = models.PositiveSmallIntegerField()
    condition = models.CharField(max_length=8, choices=[("new","New"),("used","Used")])
    fuel_type = models.CharField(max_length=10, choices=[("petrol","Petrol"),("diesel","Diesel"),("electric","Electric"),("hybrid","Hybrid"),("cng","CNG"),("other","Other")])
    transmission = models.CharField(max_length=32, blank=True)
    ex_showroom_price = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    on_road_price = models.DecimalField(max_digits=14, decimal_places=2)
    insurance_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    registration_charges = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    accessories_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    invoice_value = models.DecimalField(max_digits=14, decimal_places=2)
    vin = models.CharField(max_length=80, blank=True)
    engine_number = models.CharField(max_length=80, blank=True)
    registration_number = models.CharField(max_length=32, blank=True)
    rc_verified = models.BooleanField(default=False)
    hypothecation_status = models.CharField(max_length=32, blank=True)
    battery_capacity_kwh = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    battery_warranty_months = models.PositiveSmallIntegerField(null=True, blank=True)
    charging_type = models.CharField(max_length=60, blank=True)
    manufacturer_warranty_months = models.PositiveSmallIntegerField(null=True, blank=True)
    previous_owners = models.PositiveSmallIntegerField(null=True, blank=True)
    kilometres_driven = models.PositiveIntegerField(null=True, blank=True)
    condition_notes = models.CharField(max_length=1000, blank=True)
    accident_history = models.BooleanField(null=True, blank=True)
    service_history = models.CharField(max_length=1000, blank=True)
    insurance_valid_until = models.DateField(null=True, blank=True)
    valuation_amount = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    dealer = models.ForeignKey(AutoDealer, on_delete=models.PROTECT, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["workspace","owner"], name="lending_aut_workspa_6a36ff_idx"),
            models.Index(fields=["workspace","category"], name="lending_aut_workspa_bc9414_idx"),
        ]


class AutoLoanApplication(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    product = models.ForeignKey(AutoLoanProduct, on_delete=models.PROTECT)
    vehicle = models.ForeignKey(AutoVehicle, on_delete=models.PROTECT)
    dealer = models.ForeignKey(AutoDealer, on_delete=models.PROTECT, null=True, blank=True)
    application_number = models.CharField(max_length=32, default=auto_application_number, editable=False)
    owner = models.CharField(max_length=80, db_index=True)
    branch = models.CharField(max_length=80, db_index=True, blank=True)
    employment_type = models.CharField(max_length=40)
    monthly_net_income = models.DecimalField(max_digits=14, decimal_places=2)
    business_income = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    existing_monthly_obligations = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    requested_amount = models.DecimalField(max_digits=14, decimal_places=2)
    requested_tenure_months = models.PositiveSmallIntegerField()
    down_payment = models.DecimalField(max_digits=14, decimal_places=2)
    credit_score = models.PositiveSmallIntegerField(null=True, blank=True)
    status = models.CharField(max_length=24, choices=[("draft","Draft"),("submitted","Submitted"),("document_review","Document review"),("credit_assessment","Credit assessment"),("awaiting_approval","Awaiting approval"),("approved","Approved"),("rejected","Rejected"),("sanctioned","Sanctioned"),("accepted","Accepted"),("disbursed","Disbursed"),("demo_disbursed","Demo disbursed"),("closed","Closed")], default="submitted", db_index=True)
    purpose = models.CharField(max_length=1000, blank=True)
    assigned_officer = models.CharField(max_length=80, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["workspace","application_number"], name="auto_app_workspace_number"),
            models.CheckConstraint(condition=models.Q(requested_amount__gt=0), name="auto_app_amount_positive"),
        ]
        indexes = [
            models.Index(fields=["workspace","status","created_at"], name="lending_aut_workspa_a5ff59_idx"),
            models.Index(fields=["workspace","branch","status"], name="lending_aut_workspa_597b3f_idx"),
        ]


class AutoEligibilityResult(models.Model):
    application = models.OneToOneField(AutoLoanApplication, on_delete=models.CASCADE, related_name="eligibility")
    monthly_net_income = models.DecimalField(max_digits=14, decimal_places=2)
    existing_monthly_obligations = models.DecimalField(max_digits=14, decimal_places=2)
    proposed_emi = models.DecimalField(max_digits=14, decimal_places=2)
    foir_percent = models.DecimalField(max_digits=7, decimal_places=3)
    eligible_vehicle_value = models.DecimalField(max_digits=14, decimal_places=2)
    ltv_percent = models.DecimalField(max_digits=7, decimal_places=3)
    down_payment = models.DecimalField(max_digits=14, decimal_places=2)
    maximum_eligible_amount = models.DecimalField(max_digits=14, decimal_places=2)
    maximum_affordable_emi = models.DecimalField(max_digits=14, decimal_places=2)
    risk_grade = models.CharField(max_length=8, choices=[("low","Low"),("medium","Medium"),("high","High")])
    credit_score = models.PositiveSmallIntegerField(null=True, blank=True)
    eligible = models.BooleanField(default=False)
    assessed_by = models.CharField(max_length=80)
    assessed_at = models.DateTimeField(auto_now_add=True)


class AutoApproval(models.Model):
    application = models.ForeignKey(AutoLoanApplication, on_delete=models.PROTECT, related_name="approvals")
    level = models.PositiveSmallIntegerField()
    actor = models.CharField(max_length=80)
    role = models.CharField(max_length=80)
    decision = models.CharField(max_length=12, choices=[("approved","Approved"),("rejected","Rejected"),("more_info","Additional information requested")])
    remarks = models.CharField(max_length=2000)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["level","created_at"]
        constraints = [models.UniqueConstraint(fields=["application","level"], name="auto_approval_level_once")]


class AutoLoanAccount(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    application = models.OneToOneField(AutoLoanApplication, on_delete=models.PROTECT, related_name="loan_account")
    account_number = models.CharField(max_length=32, default=auto_account_number, editable=False)
    principal = models.DecimalField(max_digits=14, decimal_places=2)
    outstanding_principal = models.DecimalField(max_digits=14, decimal_places=2)
    interest_rate = models.DecimalField(max_digits=6, decimal_places=3)
    tenure_months = models.PositiveSmallIntegerField()
    disbursed_on = models.DateField()
    first_emi_date = models.DateField()
    maturity_date = models.DateField()
    status = models.CharField(max_length=8, choices=[("active","Active"),("overdue","Overdue"),("closed","Closed")], default="active")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["workspace","account_number"], name="auto_account_number")]
        indexes = [models.Index(fields=["workspace","status"], name="lending_aut_workspa_2fd4fc_idx")]


class AutoEMISchedule(models.Model):
    account = models.ForeignKey(AutoLoanAccount, on_delete=models.PROTECT, related_name="schedule")
    installment_number = models.PositiveSmallIntegerField()
    due_date = models.DateField()
    opening_balance = models.DecimalField(max_digits=14, decimal_places=2)
    emi_amount = models.DecimalField(max_digits=14, decimal_places=2)
    principal_component = models.DecimalField(max_digits=14, decimal_places=2)
    interest_component = models.DecimalField(max_digits=14, decimal_places=2)
    closing_balance = models.DecimalField(max_digits=14, decimal_places=2)
    paid_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    status = models.CharField(max_length=24, choices=[("due","Due"),("partial","Partially paid"),("paid","Paid"),("paid_advance","Paid in Advance"),("overdue","Overdue")], default="due")
    actual_payment_date = models.DateField(null=True, blank=True)
    payment_type = models.CharField(max_length=8, choices=[("regular","Regular EMI"),("advance","Advance EMI")], blank=True)

    class Meta:
        ordering = ["installment_number"]
        constraints = [models.UniqueConstraint(fields=["account","installment_number"], name="auto_emi_account_seq")]
        indexes = [models.Index(fields=["account","due_date","status"], name="lending_aut_account_67c668_idx")]


class AutoPayment(models.Model):
    PAYMENT_TYPES = [("regular", "Regular EMI"), ("advance", "Advance EMI")]
    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("settled", "Successful"),
        ("failed", "Failed"),
        ("cancelled", "Cancelled"),
        ("refund_initiated", "Refund Initiated"),
        ("partially_refunded", "Partially Refunded"),
        ("refunded", "Refunded"),
        ("reversed", "Reversed"),
    ]
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    account = models.ForeignKey(AutoLoanAccount, on_delete=models.PROTECT, related_name="payments")
    idempotency_key = models.CharField(max_length=100)
    bank_reference = models.CharField(max_length=100, blank=True)
    provider_order_id = models.CharField(max_length=80, blank=True, null=True, unique=True)
    provider_payment_id = models.CharField(max_length=80, blank=True, null=True, unique=True)
    receipt_number = models.CharField(max_length=32, blank=True, null=True, unique=True)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    method = models.CharField(max_length=16, choices=[("upi","UPI"),("neft","NEFT"),("rtgs","RTGS"),("imps","IMPS"),("nach","NACH"),("bank_transfer","Bank transfer"),("gateway","Payment gateway")])
    gateway_method = models.CharField(max_length=32, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending")
    payment_type = models.CharField(max_length=8, choices=PAYMENT_TYPES, default="regular")
    received_at = models.DateTimeField(null=True, blank=True)
    refunded_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["workspace","idempotency_key"], name="auto_payment_idempotency"),
            models.UniqueConstraint(fields=["workspace","bank_reference"], condition=~models.Q(bank_reference=""), name="auto_payment_bank_reference"),
        ]


class AutoPaymentAttempt(models.Model):
    payment = models.ForeignKey(AutoPayment, on_delete=models.PROTECT, related_name="attempts")
    provider_payment_id = models.CharField(max_length=80, unique=True)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    status = models.CharField(max_length=12, choices=[("failed","Failed"),("captured","Captured")])
    method = models.CharField(max_length=32, blank=True)
    failure_reason = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class AutoPaymentAllocation(models.Model):
    payment = models.ForeignKey(AutoPayment, on_delete=models.PROTECT, related_name="allocations")
    installment = models.ForeignKey(AutoEMISchedule, on_delete=models.PROTECT, related_name="allocations")
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    allocation_status = models.CharField(max_length=12, choices=[("reserved","Reserved"),("settled","Settled"),("released","Released"),("reversed","Reversed")], default="settled")
    allocated_at = models.DateTimeField(null=True, blank=True)
    refunded_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["payment","installment"], name="auto_payment_allocation_once")]


class AutoPaymentRefund(models.Model):
    payment = models.ForeignKey(AutoPayment, on_delete=models.PROTECT, related_name="refunds")
    provider_refund_id = models.CharField(max_length=80, unique=True)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    status = models.CharField(max_length=12, choices=[("initiated","Initiated"),("processed","Processed"),("failed","Failed")], default="initiated")
    created_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)


class ForeclosureRequest(models.Model):
    REQUEST_STATUSES = [
        ("requested","Requested"),("calculating","Calculating"),("verified","Verified"),
        ("approval_pending","Approval pending"),("approved","Approved"),("rejected","Rejected"),
        ("payment_pending","Payment pending"),("paid","Paid"),("cancelled","Cancelled"),
        ("closed","Closed"),
    ]
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    customer = models.CharField(max_length=80, db_index=True)
    loan_account = models.ForeignKey(AutoLoanAccount, on_delete=models.PROTECT, related_name="foreclosure_requests")
    request_number = models.CharField(max_length=32, unique=True)
    preferred_payment_date = models.DateField(null=True, blank=True)
    foreclosure_reason = models.CharField(max_length=500)
    contact_number = models.CharField(max_length=24)
    email = models.EmailField(blank=True)
    additional_remarks = models.TextField(blank=True)
    request_status = models.CharField(max_length=20, choices=REQUEST_STATUSES, default="requested")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=["workspace","request_status","created_at"], name="foreclosure_status_lookup"),
            models.Index(fields=["loan_account","request_status"], name="foreclosure_account_status"),
        ]


class ForeclosureCalculation(models.Model):
    foreclosure_request = models.OneToOneField(ForeclosureRequest, on_delete=models.PROTECT, related_name="calculation")
    outstanding_principal = models.DecimalField(max_digits=14, decimal_places=2)
    accrued_interest = models.DecimalField(max_digits=14, decimal_places=2)
    overdue_dues = models.DecimalField(max_digits=14, decimal_places=2)
    unpaid_interest = models.DecimalField(max_digits=14, decimal_places=2)
    foreclosure_charges = models.DecimalField(max_digits=14, decimal_places=2)
    applicable_tax = models.DecimalField(max_digits=14, decimal_places=2)
    late_payment_charges = models.DecimalField(max_digits=14, decimal_places=2)
    other_dues = models.DecimalField(max_digits=14, decimal_places=2)
    eligible_credits = models.DecimalField(max_digits=14, decimal_places=2)
    total_payable = models.DecimalField(max_digits=14, decimal_places=2)
    statement_number = models.CharField(max_length=32, unique=True)
    calculation_date = models.DateTimeField(auto_now_add=True)
    quote_valid_until = models.DateTimeField()
    verified = models.BooleanField(default=False)
    policy_snapshot = models.JSONField(default=dict, blank=True)
    breakdown = models.JSONField(default=dict, blank=True)


class ForeclosureApproval(models.Model):
    foreclosure_request = models.ForeignKey(ForeclosureRequest, on_delete=models.PROTECT, related_name="approvals")
    approver = models.CharField(max_length=80)
    approver_name = models.CharField(max_length=120)
    employee_id = models.CharField(max_length=80, blank=True)
    approval_level = models.PositiveSmallIntegerField(default=1)
    approval_status = models.CharField(max_length=12, choices=[("approved","Approved"),("rejected","Rejected"),("correction","Correction requested")])
    remarks = models.TextField(blank=True)
    previous_status = models.CharField(max_length=20)
    updated_status = models.CharField(max_length=20)
    approved_at = models.DateTimeField(auto_now_add=True)


class ForeclosurePayment(models.Model):
    foreclosure_request = models.OneToOneField(ForeclosureRequest, on_delete=models.PROTECT, related_name="payment")
    provider_order_id = models.CharField(max_length=80, unique=True)
    provider_payment_id = models.CharField(max_length=80, blank=True, unique=True, null=True)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    status = models.CharField(max_length=20, choices=[("pending","Pending"),("settled","Successful"),("failed","Failed"),("refunded","Refunded"),("reversed","Reversed")], default="pending")
    gateway_method = models.CharField(max_length=32, blank=True)
    receipt_number = models.CharField(max_length=32, blank=True)
    received_at = models.DateTimeField(null=True, blank=True)
    idempotency_key = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["foreclosure_request","idempotency_key"], name="foreclosure_payment_idempotency")]


class LoanSettlement(models.Model):
    SETTLEMENT_STATUSES = [
        ("requested","Requested"),("eligible","Eligible"),("proposal","Proposal"),
        ("verification_pending","Verification pending"),("approval_pending","Approval pending"),
        ("approved","Approved"),("accepted","Accepted"),("rejected","Rejected"),
        ("payment_pending","Payment pending"),("partially_paid","Partially paid"),
        ("completed","Completed"),("failed","Failed"),
    ]
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    customer = models.CharField(max_length=80, db_index=True)
    loan_account = models.ForeignKey(AutoLoanAccount, on_delete=models.PROTECT, related_name="settlements")
    settlement_reference = models.CharField(max_length=32, unique=True)
    original_outstanding = models.DecimalField(max_digits=14, decimal_places=2)
    principal_outstanding = models.DecimalField(max_digits=14, decimal_places=2)
    interest_outstanding = models.DecimalField(max_digits=14, decimal_places=2)
    overdue_dues = models.DecimalField(max_digits=14, decimal_places=2)
    penal_charges = models.DecimalField(max_digits=14, decimal_places=2)
    proposed_amount = models.DecimalField(max_digits=14, decimal_places=2)
    approved_amount = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    waiver_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    waiver_breakdown = models.JSONField(default=dict, blank=True)
    settlement_reason = models.TextField()
    settlement_status = models.CharField(max_length=20, choices=SETTLEMENT_STATUSES, default="requested")
    payment_deadline = models.DateField(null=True, blank=True)
    validity_until = models.DateTimeField(null=True, blank=True)
    approved_by = models.CharField(max_length=80, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class LoanSettlementPayment(models.Model):
    settlement = models.ForeignKey(LoanSettlement, on_delete=models.PROTECT, related_name="payments")
    provider_order_id = models.CharField(max_length=80, unique=True)
    provider_payment_id = models.CharField(max_length=80, blank=True, null=True, unique=True)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    status = models.CharField(max_length=20, choices=[("pending","Pending"),("settled","Successful"),("failed","Failed"),("refunded","Refunded"),("reversed","Reversed")], default="pending")
    receipt_number = models.CharField(max_length=32, blank=True)
    received_at = models.DateTimeField(null=True, blank=True)
    idempotency_key = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["settlement","idempotency_key"], name="settlement_payment_idempotency")]


class LoanClosure(models.Model):
    CLOSURE_TYPES = [("normal","Normal Loan Closure"),("foreclosure","Foreclosure Closure"),("settlement","Settlement Closure"),("special","Approved Special Closure")]
    CLOSURE_STATUSES = [("closure_pending","Closure pending"),("approval_pending","Approval pending"),("closed","Closed"),("rejected","Rejected")]
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    loan_account = models.OneToOneField(AutoLoanAccount, on_delete=models.PROTECT, related_name="closure")
    closure_reference = models.CharField(max_length=32, unique=True)
    closure_type = models.CharField(max_length=12, choices=CLOSURE_TYPES)
    final_outstanding = models.DecimalField(max_digits=14, decimal_places=2)
    closure_status = models.CharField(max_length=20, choices=CLOSURE_STATUSES, default="closure_pending")
    approved_by = models.CharField(max_length=80, blank=True)
    approval_remarks = models.TextField(blank=True)
    closure_date = models.DateField(null=True, blank=True)
    source_foreclosure = models.OneToOneField(ForeclosureRequest, on_delete=models.PROTECT, null=True, blank=True, related_name="closure")
    source_settlement = models.OneToOneField(LoanSettlement, on_delete=models.PROTECT, null=True, blank=True, related_name="closure")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class LoanClosureApproval(models.Model):
    closure = models.ForeignKey(LoanClosure, on_delete=models.PROTECT, related_name="approvals")
    approver = models.CharField(max_length=80)
    approver_name = models.CharField(max_length=120)
    employee_id = models.CharField(max_length=80, blank=True)
    approval_status = models.CharField(max_length=12, choices=[("approved","Approved"),("rejected","Rejected")])
    remarks = models.TextField(blank=True)
    previous_status = models.CharField(max_length=20)
    updated_status = models.CharField(max_length=20)
    approved_at = models.DateTimeField(auto_now_add=True)


class LoanCertificate(models.Model):
    CERTIFICATE_TYPES = [("NDC","No Dues Certificate"),("NOC","No Objection Certificate")]
    CERTIFICATE_STATUSES = [("issued","Issued"),("reissued","Reissued"),("superseded","Superseded"),("revoked","Revoked")]
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    loan_account = models.ForeignKey(AutoLoanAccount, on_delete=models.PROTECT, related_name="certificates")
    closure = models.ForeignKey(LoanClosure, on_delete=models.PROTECT, related_name="certificates")
    certificate_number = models.CharField(max_length=32, unique=True)
    certificate_type = models.CharField(max_length=4, choices=CERTIFICATE_TYPES)
    issue_date = models.DateField(auto_now_add=True)
    document_file = models.CharField(max_length=500, blank=True)
    document_hash = models.CharField(max_length=64, blank=True)
    issued_by = models.CharField(max_length=80, blank=True)
    issued_at = models.DateTimeField(null=True, blank=True)
    certificate_status = models.CharField(max_length=12, choices=CERTIFICATE_STATUSES, default="issued")
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.CharField(max_length=80, blank=True)
    verification_token = models.CharField(max_length=64, unique=True)
    superseded_certificate = models.OneToOneField("self", on_delete=models.PROTECT, null=True, blank=True, related_name="replacement")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["closure","certificate_type"], condition=models.Q(certificate_status__in=("issued","reissued")), name="unique_active_closure_certificate"),
        ]


class CertificateAuditLog(models.Model):
    certificate = models.ForeignKey(LoanCertificate, on_delete=models.PROTECT, related_name="audit_logs")
    action = models.CharField(max_length=20)
    performed_by = models.CharField(max_length=80)
    remarks = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class NOCRequest(models.Model):
    REQUEST_STATUSES = [
        ("requested", "Requested"),
        ("finance_verified", "Finance verified"),
        ("approval_pending", "Approval pending"),
        ("approved", "Approved"),
        ("issued", "Issued"),
        ("rejected", "Rejected"),
        ("cancelled", "Cancelled"),
    ]

    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    loan_account = models.ForeignKey(
        AutoLoanAccount,
        on_delete=models.PROTECT,
        related_name="noc_requests",
    )
    customer = models.CharField(max_length=80, db_index=True)
    request_number = models.CharField(max_length=32, unique=True)
    request_status = models.CharField(
        max_length=20, choices=REQUEST_STATUSES, default="requested"
    )
    finance_verified_by = models.CharField(max_length=80, blank=True)
    finance_verified_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.CharField(max_length=80, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    remarks = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-pk"]


class AutoSanction(models.Model):
    application = models.OneToOneField(AutoLoanApplication, on_delete=models.PROTECT, related_name="sanction")
    approved_amount = models.DecimalField(max_digits=14, decimal_places=2)
    interest_rate = models.DecimalField(max_digits=6, decimal_places=3)
    tenure_months = models.PositiveSmallIntegerField()
    terms = models.TextField()
    issued_by = models.CharField(max_length=80)
    issued_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateField()
    accepted_at = models.DateTimeField(null=True, blank=True)


class LoanSanctionLetter(models.Model):
    LETTER_STATUSES = [
        ("issued", "Issued"),
        ("reissued", "Reissued"),
        ("superseded", "Superseded"),
        ("revoked", "Revoked"),
    ]

    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    application = models.ForeignKey(
        AutoLoanApplication,
        on_delete=models.PROTECT,
        related_name="sanction_letters",
    )
    reference_number = models.CharField(max_length=32, unique=True)
    sanction_letter_number = models.CharField(max_length=32, unique=True)
    document_file = models.CharField(max_length=500, blank=True)
    document_hash = models.CharField(max_length=64, blank=True)
    verification_token = models.CharField(max_length=64, unique=True)
    status = models.CharField(
        max_length=12, choices=LETTER_STATUSES, default="issued"
    )
    issued_by = models.CharField(max_length=80)
    approver_snapshot = models.JSONField(default=dict, blank=True)
    issued_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateField()
    accepted_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    superseded_letter = models.OneToOneField(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="replacement",
    )


class AutoDisbursement(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    application = models.OneToOneField(AutoLoanApplication, on_delete=models.PROTECT, related_name="disbursement")
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    bank_reference = models.CharField(max_length=80)
    settled_on = models.DateField()
    confirmed_by = models.CharField(max_length=80)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["workspace","bank_reference"], name="auto_disbursement_bank_ref")]


class LoanDisbursement(models.Model):
    STATUS_CHOICES = [
        ("finance_review", "Finance Review"),
        ("ready_for_branch", "Ready for Branch Approval"),
        ("approved", "Approved for Disbursement"),
        ("awaiting_head_office", "Awaiting Head Office Approval"),
        ("on_hold", "On Hold"),
        ("rejected", "Rejected"),
        ("processing", "Processing"),
        ("failed", "Failed"),
        ("disbursed", "Successfully Disbursed"),
        ("demo_processing", "Demo Payment Processing"),
        ("demo_failed", "Demo Payment Failed"),
        ("demo_disbursed", "Demo Payment Successful"),
    ]
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    application = models.ForeignKey(
        AutoLoanApplication, on_delete=models.PROTECT, null=True, blank=True,
        related_name="disbursement_cases",
    )
    application_reference = models.CharField(max_length=80)
    branch = models.CharField(max_length=200, db_index=True)
    owner = models.CharField(max_length=80)
    status = models.CharField(max_length=24, choices=STATUS_CHOICES, default="finance_review", db_index=True)
    approved_amount = models.DecimalField(max_digits=14, decimal_places=2)
    final_disbursement_amount = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    finance_verified_by = models.CharField(max_length=80, blank=True)
    finance_verified_at = models.DateTimeField(null=True, blank=True)
    finance_remarks = models.TextField(blank=True)
    checklist = models.JSONField(default=dict, blank=True)
    approved_by = models.CharField(max_length=80, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    approval_reference = models.CharField(max_length=40, blank=True)
    approval_remarks = models.TextField(blank=True)
    hold_reason = models.TextField(blank=True)
    disbursement_type = models.CharField(max_length=16, default="dealer")
    beneficiary_reference = models.CharField(max_length=80, blank=True)
    demo_details_snapshot = models.JSONField(default=dict, blank=True)
    provider_name = models.CharField(max_length=80, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        constraints = [
            models.UniqueConstraint(fields=["workspace", "application_reference"], name="disbursement_workspace_reference"),
        ]
        indexes = [
            models.Index(fields=["workspace", "branch", "status"], name="disbursement_branch_status"),
        ]


class DisbursementTransaction(models.Model):
    STATUS_CHOICES = [("processing", "Processing"), ("succeeded", "Succeeded"), ("failed", "Failed")]
    case = models.ForeignKey(LoanDisbursement, on_delete=models.PROTECT, related_name="transactions")
    idempotency_key = models.CharField(max_length=100)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES)
    is_sandbox = models.BooleanField(default=False)
    provider_reference = models.CharField(max_length=100, blank=True)
    failure_reason = models.TextField(blank=True)
    created_by = models.CharField(max_length=80)
    created_at = models.DateTimeField(auto_now_add=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["case", "idempotency_key"], name="disbursement_transaction_idempotency"),
            models.UniqueConstraint(fields=["provider_reference"], condition=~models.Q(provider_reference=""), name="disbursement_provider_reference_unique"),
        ]


class DisbursementHistory(models.Model):
    case = models.ForeignKey(LoanDisbursement, on_delete=models.PROTECT, related_name="history")
    actor = models.CharField(max_length=80)
    actor_role = models.CharField(max_length=80)
    action = models.CharField(max_length=40)
    previous_status = models.CharField(max_length=24, blank=True)
    new_status = models.CharField(max_length=24, blank=True)
    remarks = models.TextField(blank=True)
    approval_reference = models.CharField(max_length=40, blank=True)
    transaction_reference = models.CharField(max_length=100, blank=True)
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "pk"]


class DisbursementChecklist(models.Model):
    case = models.ForeignKey(LoanDisbursement, on_delete=models.PROTECT, related_name="checklists")
    stage = models.CharField(max_length=16)
    values = models.JSONField(default=dict)
    completed = models.BooleanField(default=False)
    completed_by = models.CharField(max_length=80)
    completed_at = models.DateTimeField(null=True, blank=True)


class DealerBankAccount(models.Model):
    ACCOUNT_TYPES = [("current", "Current"), ("savings", "Savings")]
    VERIFICATION_STATUSES = [
        ("pending", "Pending verification"),
        ("verified", "Verified"),
        ("rejected", "Rejected"),
    ]

    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    dealer = models.ForeignKey(
        AutoDealer, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="bank_accounts",
    )
    account_holder_name = models.CharField(max_length=160)
    bank_name = models.CharField(max_length=120)
    branch_name = models.CharField(max_length=120)
    bank_branch_address = models.CharField(max_length=500, blank=True)
    account_number_encrypted = models.TextField()
    account_number_last_four = models.CharField(max_length=4)
    account_fingerprint = models.CharField(max_length=64, db_index=True)
    ifsc_code = models.CharField(max_length=11)
    account_type = models.CharField(max_length=8, choices=ACCOUNT_TYPES)
    bank_proof = models.FileField(upload_to="dealer-bank-proofs/", blank=True)
    verification_status = models.CharField(
        max_length=16, choices=VERIFICATION_STATUSES, default="pending"
    )
    is_active = models.BooleanField(default=True)
    created_by = models.CharField(max_length=80)
    updated_by = models.CharField(max_length=80, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        indexes = [
            models.Index(fields=["workspace", "dealer", "is_active"], name="dealer_bank_active_idx"),
        ]


class DealerDisbursement(models.Model):
    PAYMENT_STATUSES = [
        ("DRAFT", "Draft"),
        ("BANK_DETAILS_PENDING", "Bank Details Pending"),
        ("BANK_DETAILS_VERIFIED", "Bank Details Verified"),
        ("PENDING_APPROVAL", "Pending Approval"),
        ("READY_FOR_DISBURSEMENT", "Ready for Disbursement"),
        ("PROCESSING", "Processing"),
        ("SUCCESS", "Success"),
        ("FAILED", "Failed"),
        ("REVERSED", "Reversed"),
    ]

    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    loan_application = models.ForeignKey(
        "AutoLoanApplication", on_delete=models.PROTECT, null=True, blank=True,
        related_name="dealer_disbursements",
    )
    loan_application_reference = models.CharField(max_length=80)
    dealer = models.ForeignKey(AutoDealer, on_delete=models.SET_NULL, null=True, blank=True)
    dealer_name = models.CharField(max_length=160, blank=True, default="")
    dealer_bank_account = models.ForeignKey(
        DealerBankAccount, on_delete=models.PROTECT, related_name="disbursements"
    )
    details_snapshot = models.JSONField(default=dict, blank=True)
    invoice_number = models.CharField(max_length=80)
    dealer_invoice_amount = models.DecimalField(max_digits=14, decimal_places=2)
    approved_amount = models.DecimalField(max_digits=14, decimal_places=2)
    disbursement_amount = models.DecimalField(max_digits=14, decimal_places=2)
    payment_remarks = models.TextField(blank=True)
    disbursement_reference = models.CharField(max_length=100, blank=True)
    payment_provider = models.CharField(max_length=40, default="DEMO")
    provider_transaction_id = models.CharField(max_length=100, blank=True)
    idempotency_key = models.CharField(max_length=100)
    payment_status = models.CharField(
        max_length=32, choices=PAYMENT_STATUSES, default="DRAFT", db_index=True
    )
    initiated_by = models.CharField(max_length=80)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["workspace", "idempotency_key"],
                name="dealer_disbursement_workspace_idem",
            ),
        ]


class DemoDisbursementBeneficiary(models.Model):
    ACCOUNT_TYPES = [("current", "Current"), ("savings", "Savings")]
    VERIFICATION_STATUSES = [
        ("pending", "Pending"),
        ("demo_verified", "Demo verified"),
    ]
    case = models.ForeignKey(
        LoanDisbursement, on_delete=models.PROTECT, related_name="demo_beneficiaries"
    )
    dealer = models.ForeignKey(
        AutoDealer, on_delete=models.PROTECT, null=True, blank=True
    )
    beneficiary_reference = models.CharField(max_length=80)
    account_holder_name = models.CharField(max_length=160)
    bank_name = models.CharField(max_length=120)
    bank_branch = models.CharField(max_length=120)
    masked_account_number = models.CharField(max_length=24)
    account_fingerprint = models.CharField(max_length=64)
    ifsc_code = models.CharField(max_length=11)
    account_type = models.CharField(max_length=8, choices=ACCOUNT_TYPES)
    verification_status = models.CharField(
        max_length=16, choices=VERIFICATION_STATUSES, default="pending"
    )
    is_active = models.BooleanField(default=True)
    created_by = models.CharField(max_length=80)
    verified_by = models.CharField(max_length=80, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["case"],
                condition=models.Q(is_active=True),
                name="demo_beneficiary_active_case",
            )
        ]


class DemoCentralBankAccount(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    account_reference = models.CharField(max_length=40)
    company_name = models.CharField(max_length=160, default="POTLA Finance Solutions")
    bank_name = models.CharField(max_length=120)
    branch_name = models.CharField(max_length=120)
    account_holder_name = models.CharField(max_length=160)
    account_number_encrypted = models.TextField()
    account_number_last_four = models.CharField(max_length=4)
    ifsc_code = models.CharField(max_length=11)
    account_type = models.CharField(
        max_length=32, default="Head Office Central Account"
    )
    currency = models.CharField(max_length=3, default="INR")
    opening_demo_balance = models.DecimalField(max_digits=16, decimal_places=2)
    neft_charge = models.DecimalField(
        max_digits=10, decimal_places=2, default=Decimal("25.00")
    )
    rtgs_charge = models.DecimalField(
        max_digits=10, decimal_places=2, default=Decimal("50.00")
    )
    rtgs_minimum = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("200000.00")
    )
    maker_checker_enabled = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    created_by = models.CharField(max_length=80)
    updated_by = models.CharField(max_length=80, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["workspace", "account_reference"],
                name="demo_central_account_reference",
            )
        ]
        indexes = [
            models.Index(
                fields=["workspace", "is_active"], name="demo_central_active_idx"
            )
        ]


class DemoDisbursementPayment(models.Model):
    STATUSES = [
        ("awaiting_approval", "Awaiting Checker Authorization"),
        ("pending", "Pending"),
        ("successful", "Successful"),
        ("failed", "Failed"),
    ]
    PAYMENT_TYPES = [("full", "Full"), ("partial", "Partial")]
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    case = models.ForeignKey(
        LoanDisbursement, on_delete=models.PROTECT, related_name="demo_payments"
    )
    source_account = models.ForeignKey(
        DemoCentralBankAccount,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="payments",
    )
    beneficiary = models.ForeignKey(
        DemoDisbursementBeneficiary, on_delete=models.PROTECT, related_name="payments"
    )
    attempt_number = models.PositiveSmallIntegerField()
    idempotency_key = models.CharField(max_length=100)
    transaction_reference = models.CharField(max_length=40, unique=True)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    transaction_charges = models.DecimalField(
        max_digits=10, decimal_places=2, default=Decimal("0.00")
    )
    total_debit = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    payment_type = models.CharField(max_length=8, choices=PAYMENT_TYPES)
    status = models.CharField(max_length=24, choices=STATUSES)
    payment_mode = models.CharField(max_length=16, default="DEMO/SANDBOX")
    simulated_utr_reference = models.CharField(
        max_length=48, blank=True, null=True, unique=True
    )
    simulator_outcome = models.CharField(max_length=12)
    processed_by = models.CharField(max_length=80)
    authorized_by = models.CharField(max_length=80, blank=True)
    authorized_at = models.DateTimeField(null=True, blank=True)
    source_account_snapshot = models.JSONField(default=dict, blank=True)
    remarks = models.TextField(blank=True)
    failure_reason = models.TextField(blank=True)
    response_details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["workspace", "idempotency_key"],
                name="demo_payment_workspace_idem",
            ),
            models.UniqueConstraint(
                fields=["case", "attempt_number"], name="demo_payment_case_attempt"
            ),
            models.UniqueConstraint(
                fields=["case"],
                condition=models.Q(status__in=["pending", "awaiting_approval"]),
                name="demo_payment_one_pending_case",
            ),
        ]


class DemoBankLedger(models.Model):
    DIRECTIONS = [("debit", "Debit"), ("credit", "Credit")]
    account = models.ForeignKey(
        DemoCentralBankAccount, on_delete=models.PROTECT, related_name="ledger_entries"
    )
    payment = models.OneToOneField(
        DemoDisbursementPayment,
        on_delete=models.PROTECT,
        related_name="central_ledger_entry",
    )
    direction = models.CharField(max_length=8, choices=DIRECTIONS, default="debit")
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    balance_before = models.DecimalField(max_digits=16, decimal_places=2)
    balance_after = models.DecimalField(max_digits=16, decimal_places=2)
    transaction_reference = models.CharField(max_length=48, unique=True)
    memo = models.CharField(max_length=200)
    created_by = models.CharField(max_length=80)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]


class DemoDisbursementReceipt(models.Model):
    payment = models.OneToOneField(
        DemoDisbursementPayment, on_delete=models.PROTECT, related_name="receipt"
    )
    receipt_number = models.CharField(max_length=48, unique=True)
    issued_at = models.DateTimeField(auto_now_add=True)


class DemoFinanceLedgerEntry(models.Model):
    DIRECTIONS = [("debit", "Debit"), ("credit", "Credit")]
    payment = models.ForeignKey(
        DemoDisbursementPayment, on_delete=models.PROTECT, related_name="ledger_entries"
    )
    account_code = models.CharField(max_length=40)
    direction = models.CharField(max_length=8, choices=DIRECTIONS)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["payment", "direction"], name="demo_ledger_payment_direction"
            )
        ]


class DemoLoanAccount(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    application = models.OneToOneField(
        AutoLoanApplication, on_delete=models.PROTECT, related_name="demo_loan_account"
    )
    payment = models.ForeignKey(
        DemoDisbursementPayment, on_delete=models.PROTECT, related_name="demo_accounts"
    )
    account_number = models.CharField(max_length=40, unique=True)
    principal = models.DecimalField(max_digits=14, decimal_places=2)
    outstanding_principal = models.DecimalField(max_digits=14, decimal_places=2)
    interest_rate = models.DecimalField(max_digits=6, decimal_places=3)
    tenure_months = models.PositiveSmallIntegerField()
    disbursed_on = models.DateField()
    first_emi_date = models.DateField()
    maturity_date = models.DateField()
    status = models.CharField(max_length=8, default="active")
    created_at = models.DateTimeField(auto_now_add=True)


class DemoLoanEMISchedule(models.Model):
    account = models.ForeignKey(
        DemoLoanAccount, on_delete=models.PROTECT, related_name="schedule"
    )
    installment_number = models.PositiveSmallIntegerField()
    due_date = models.DateField()
    opening_balance = models.DecimalField(max_digits=14, decimal_places=2)
    emi_amount = models.DecimalField(max_digits=14, decimal_places=2)
    principal_component = models.DecimalField(max_digits=14, decimal_places=2)
    interest_component = models.DecimalField(max_digits=14, decimal_places=2)
    closing_balance = models.DecimalField(max_digits=14, decimal_places=2)

    class Meta:
        ordering = ["installment_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["account", "installment_number"],
                name="demo_emi_account_sequence",
            )
        ]


class DisbursementApproval(models.Model):
    case = models.ForeignKey(LoanDisbursement, on_delete=models.PROTECT, related_name="approvals")
    actor = models.CharField(max_length=80)
    role = models.CharField(max_length=80)
    decision = models.CharField(max_length=16)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    reference = models.CharField(max_length=40)
    remarks = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "pk"]


class LenderInstitution(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    code = models.SlugField(max_length=80)
    name = models.CharField(max_length=180)
    institution_type = models.CharField(max_length=20, choices=[("bank","Bank"),("nbfc","NBFC"),("vehicle_finance","Vehicle finance company")])
    sector = models.CharField(max_length=20, choices=[("public","Public sector"),("private","Private sector"),("nbfc","NBFC")], default="private")
    logo = models.URLField(blank=True)
    website = models.URLField(blank=True)
    active = models.BooleanField(default=True)
    integration_mode = models.CharField(max_length=20, choices=[("none","Manual referral"),("api","Lender API"),("portal","Authorized portal")], default="none")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["workspace","code"], name="lender_workspace_code")]
        indexes = [models.Index(fields=["workspace","active","institution_type"], name="lender_workspace_active")]


class LenderBranch(models.Model):
    lender = models.ForeignKey(LenderInstitution, on_delete=models.PROTECT, related_name="branches")
    name = models.CharField(max_length=160)
    branch_code = models.CharField(max_length=60, blank=True)
    address = models.CharField(max_length=500, blank=True)
    city = models.CharField(max_length=100, blank=True)
    state = models.CharField(max_length=100, blank=True)
    phone = models.CharField(max_length=24, blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["lender","branch_code"], name="lender_branch_code")]


class LenderProductCategory(models.Model):
    code = models.SlugField(max_length=80, unique=True)
    name = models.CharField(max_length=120)
    active = models.BooleanField(default=True)


class LenderProduct(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    lender = models.ForeignKey(LenderInstitution, on_delete=models.PROTECT, related_name="products")
    category = models.ForeignKey(LenderProductCategory, on_delete=models.PROTECT)
    code = models.SlugField(max_length=100)
    name = models.CharField(max_length=180)
    published = models.BooleanField(default=False)
    approval_status = models.CharField(max_length=20, choices=[("draft","Draft"),("pending","Pending verification"),("approved","Approved"),("rejected","Rejected")], default="pending")
    active = models.BooleanField(default=True)
    minimum_amount = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    maximum_amount = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    minimum_tenure_months = models.PositiveSmallIntegerField(default=6)
    maximum_tenure_months = models.PositiveSmallIntegerField(default=84)
    required_documents = models.JSONField(default=list, blank=True)
    eligibility_criteria = models.JSONField(default=dict, blank=True)
    verification_source = models.URLField(blank=True)
    verification_date = models.DateField(null=True, blank=True)
    offer_expiry = models.DateField(null=True, blank=True)
    last_updated_by = models.CharField(max_length=80, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["workspace","lender","category","code"], name="lender_product_unique")]
        indexes = [models.Index(fields=["workspace","published","active"], name="lender_product_public")]


class LenderInterestRate(models.Model):
    product = models.ForeignKey(LenderProduct, on_delete=models.PROTECT, related_name="rates")
    minimum_rate = models.DecimalField(max_digits=6, decimal_places=3, null=True, blank=True)
    maximum_rate = models.DecimalField(max_digits=6, decimal_places=3, null=True, blank=True)
    quoted_rate = models.DecimalField(max_digits=6, decimal_places=3, null=True, blank=True)
    interest_type = models.CharField(max_length=10, choices=[("fixed","Fixed"),("floating","Floating")], default="fixed")
    calculation_method = models.CharField(max_length=40, blank=True)
    calculation_basis = models.CharField(max_length=40, blank=True)
    effective_date = models.DateField(null=True, blank=True)
    expiry_date = models.DateField(null=True, blank=True)
    date_last_verified = models.DateField(null=True, blank=True)
    verification_source = models.URLField(blank=True)
    source_document = models.CharField(max_length=255, blank=True)
    source_type = models.CharField(max_length=40, choices=[("official_website","Official lender website"),("official_schedule","Official lender rate schedule"),("official_quotation","Official lender quotation"),("authorized_api","Authorized lender API"),("pending_admin","Administrator-entered pending verification")], default="pending_admin")
    approval_status = models.CharField(max_length=20, choices=[("draft","Draft"),("pending","Pending verification"),("approved","Approved"),("rejected","Rejected")], default="pending")
    published = models.BooleanField(default=False)
    last_updated_by = models.CharField(max_length=80, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class LenderInterestRateVersion(models.Model):
    rate = models.ForeignKey(LenderInterestRate, on_delete=models.PROTECT, related_name="versions")
    snapshot = models.JSONField(default=dict)
    effective_date = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.CharField(max_length=80, blank=True)


class LenderCharge(models.Model):
    product = models.ForeignKey(LenderProduct, on_delete=models.PROTECT, related_name="charges")
    code = models.SlugField(max_length=80)
    name = models.CharField(max_length=160)
    charge_type = models.CharField(max_length=20, choices=[("fixed","Fixed"),("percentage","Percentage"),("min_max","Minimum/maximum")], default="fixed")
    amount = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    percentage = models.DecimalField(max_digits=7, decimal_places=3, null=True, blank=True)
    minimum_amount = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    maximum_amount = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    gst_applicable = models.BooleanField(default=True)
    mandatory = models.BooleanField(default=False)
    conditional = models.BooleanField(default=False)
    refundable = models.BooleanField(default=False)
    payment_timing = models.CharField(max_length=30, choices=[("upfront","Upfront"),("later","Later"),("disbursement","Deducted from disbursement"),("separate","Paid separately")], default="upfront")
    effective_date = models.DateField(null=True, blank=True)
    expiry_date = models.DateField(null=True, blank=True)
    source_url = models.URLField(blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["product","code"], name="lender_charge_unique")]


class LenderChargeVersion(models.Model):
    charge = models.ForeignKey(LenderCharge, on_delete=models.PROTECT, related_name="versions")
    snapshot = models.JSONField(default=dict)
    effective_date = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class LenderDownPaymentRule(models.Model):
    product = models.ForeignKey(LenderProduct, on_delete=models.PROTECT, related_name="down_payment_rules")
    new_vehicle_funding_limit = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    used_vehicle_funding_limit = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    minimum_customer_contribution = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    vehicle_age_condition = models.CharField(max_length=255, blank=True)
    valuation_basis = models.CharField(max_length=255, blank=True)
    funding_basis = models.CharField(max_length=255, blank=True)
    active = models.BooleanField(default=True)


class LenderLTVRule(models.Model):
    product = models.ForeignKey(LenderProduct, on_delete=models.PROTECT, related_name="ltv_rules")
    maximum_ltv = models.DecimalField(max_digits=5, decimal_places=2)
    vehicle_age_maximum_years = models.PositiveSmallIntegerField(null=True, blank=True)
    new_vehicle_rule = models.JSONField(default=dict, blank=True)
    used_vehicle_rule = models.JSONField(default=dict, blank=True)
    customer_exception = models.CharField(max_length=500, blank=True)
    active = models.BooleanField(default=True)


class LenderEligibilityRule(models.Model):
    product = models.ForeignKey(LenderProduct, on_delete=models.PROTECT, related_name="eligibility_rules")
    minimum_income = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    minimum_credit_score = models.PositiveSmallIntegerField(null=True, blank=True)
    maximum_foir = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    employment_types = models.JSONField(default=list, blank=True)
    minimum_age = models.PositiveSmallIntegerField(null=True, blank=True)
    maximum_age = models.PositiveSmallIntegerField(null=True, blank=True)
    active = models.BooleanField(default=True)


class LenderProductDocument(models.Model):
    product = models.ForeignKey(LenderProduct, on_delete=models.PROTECT, related_name="documents")
    document_name = models.CharField(max_length=160)
    mandatory = models.BooleanField(default=True)
    conditional_rule = models.CharField(max_length=500, blank=True)


class LenderOfferApproval(models.Model):
    product = models.ForeignKey(LenderProduct, on_delete=models.PROTECT, related_name="approvals")
    actor = models.CharField(max_length=80)
    status = models.CharField(max_length=20, choices=[("pending","Pending"),("approved","Approved"),("rejected","Rejected")], default="pending")
    remarks = models.CharField(max_length=2000, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class LenderOfferPublication(models.Model):
    product = models.ForeignKey(LenderProduct, on_delete=models.PROTECT, related_name="publications")
    published_by = models.CharField(max_length=80)
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)
    published = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)


class LenderOfferSearch(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    owner = models.CharField(max_length=80)
    category_code = models.CharField(max_length=80)
    vehicle_cost = models.DecimalField(max_digits=14, decimal_places=2)
    loan_amount = models.DecimalField(max_digits=14, decimal_places=2)
    tenure_months = models.PositiveSmallIntegerField()
    monthly_income = models.DecimalField(max_digits=14, decimal_places=2)
    sort_by = models.CharField(max_length=40, default="lowest_interest")
    created_at = models.DateTimeField(auto_now_add=True)


class CustomerOfferComparison(models.Model):
    search = models.ForeignKey(LenderOfferSearch, on_delete=models.PROTECT, related_name="comparisons")
    offer_ids = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)


class SelectedLenderOffer(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    owner = models.CharField(max_length=80)
    product = models.ForeignKey(LenderProduct, on_delete=models.PROTECT)
    rate = models.DecimalField(max_digits=6, decimal_places=3)
    vehicle_cost = models.DecimalField(max_digits=14, decimal_places=2)
    loan_amount = models.DecimalField(max_digits=14, decimal_places=2)
    down_payment = models.DecimalField(max_digits=14, decimal_places=2)
    tenure_months = models.PositiveSmallIntegerField()
    offer_snapshot = models.JSONField(default=dict)
    selected_at = models.DateTimeField(auto_now_add=True)


class CustomerApplicationConsent(models.Model):
    application = models.ForeignKey(AutoLoanApplication, on_delete=models.PROTECT, related_name="lender_consents")
    selected_offer = models.ForeignKey(SelectedLenderOffer, on_delete=models.PROTECT)
    consent_text = models.TextField()
    consented = models.BooleanField(default=False)
    consented_at = models.DateTimeField(null=True, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)


class LenderApplicationRouting(models.Model):
    application = models.OneToOneField(AutoLoanApplication, on_delete=models.PROTECT, related_name="lender_routing")
    selected_offer = models.ForeignKey(SelectedLenderOffer, on_delete=models.PROTECT)
    status = models.CharField(max_length=30, choices=[("draft","Draft"),("consent_pending","Consent pending"),("manual_referral","Manual referral"),("submitted","Submitted"),("acknowledged","Acknowledged"),("rejected","Rejected"),("retry_pending","Retry pending"),("failed","Failed")], default="draft")
    lender_reference = models.CharField(max_length=100, blank=True)
    retry_count = models.PositiveSmallIntegerField(default=0)
    submitted_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)


class LenderApplicationReference(models.Model):
    routing = models.ForeignKey(LenderApplicationRouting, on_delete=models.PROTECT, related_name="references")
    reference = models.CharField(max_length=100)
    source = models.CharField(max_length=40, blank=True)
    received_at = models.DateTimeField(auto_now_add=True)


class LenderIntegrationConfiguration(models.Model):
    lender = models.OneToOneField(LenderInstitution, on_delete=models.PROTECT, related_name="integration")
    mode = models.CharField(max_length=20, choices=[("none","Manual referral"),("api","Lender API"),("portal","Authorized portal")], default="none")
    endpoint = models.URLField(blank=True)
    active = models.BooleanField(default=False)
    headers = models.JSONField(default=dict, blank=True)
    secret_reference = models.CharField(max_length=255, blank=True)
    updated_at = models.DateTimeField(auto_now=True)


class LenderAPIRequestLog(models.Model):
    routing = models.ForeignKey(LenderApplicationRouting, on_delete=models.PROTECT, related_name="request_logs")
    request_id = models.CharField(max_length=100)
    http_status = models.PositiveSmallIntegerField(null=True, blank=True)
    request_payload_hash = models.CharField(max_length=64)
    response_payload_hash = models.CharField(max_length=64, blank=True)
    attempted_at = models.DateTimeField(auto_now_add=True)
    success = models.BooleanField(default=False)
    error = models.TextField(blank=True)


class LenderStatusHistory(models.Model):
    routing = models.ForeignKey(LenderApplicationRouting, on_delete=models.PROTECT, related_name="status_history")
    status = models.CharField(max_length=30)
    note = models.CharField(max_length=2000, blank=True)
    changed_by = models.CharField(max_length=80, blank=True)
    changed_at = models.DateTimeField(auto_now_add=True)


class CustomerKYC(models.Model):
    MANUAL_REVIEW_STATUSES = [
        ("not_required", "Not required"),
        ("pending", "Pending review"),
        ("approved", "Approved"),
        ("rejected", "Rejected"),
        ("correction_required", "Correction required"),
    ]

    membership = models.OneToOneField(
        Membership, on_delete=models.PROTECT, related_name="customer_kyc"
    )
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    manual_review_status = models.CharField(
        max_length=24, choices=MANUAL_REVIEW_STATUSES, default="not_required"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class KYCConsent(models.Model):
    verification_type = models.CharField(max_length=24)
    purpose = models.CharField(max_length=200)
    consent_version = models.CharField(max_length=20, default="1")
    consented = models.BooleanField(default=False)
    consented_at = models.DateTimeField(null=True, blank=True)
    actor = models.CharField(max_length=80)
    customer_kyc = models.ForeignKey(
        CustomerKYC, on_delete=models.PROTECT, related_name="consents"
    )

    class Meta:
        ordering = ["-consented_at", "-pk"]


class KYCVerification(models.Model):
    TYPES = [
        ("pan", "PAN"),
        ("aadhaar", "Aadhaar"),
        ("digilocker", "DigiLocker"),
        ("driving_license", "Driving Licence"),
        ("vehicle_rc", "Vehicle Registration"),
        ("bank_account", "Bank Account"),
        ("ifsc", "IFSC"),
        ("gstin", "GSTIN"),
    ]
    STATUSES = [
        ("pending", "Pending"),
        ("verified", "Verified"),
        ("failed", "Failed"),
        ("provider_unavailable", "Provider unavailable"),
        ("manual_review", "Manual review"),
    ]
    MANUAL_REVIEW_STATUSES = CustomerKYC.MANUAL_REVIEW_STATUSES

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    verification_type = models.CharField(max_length=24, choices=TYPES)
    status = models.CharField(max_length=24, choices=STATUSES, default="pending")
    document_digest = models.CharField(max_length=64, blank=True)
    masked_document_number = models.CharField(max_length=40, blank=True)
    provider_reference_id = models.CharField(max_length=100, blank=True)
    provider_state_ciphertext = models.TextField(blank=True)
    provider_status = models.CharField(max_length=40, blank=True)
    result_summary = models.JSONField(blank=True, default=dict)
    failure_code = models.CharField(max_length=60, blank=True)
    manual_review_status = models.CharField(
        max_length=24, choices=MANUAL_REVIEW_STATUSES, default="not_required"
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    application = models.ForeignKey(
        AutoLoanApplication,
        on_delete=models.PROTECT,
        related_name="kyc_verifications",
        null=True,
        blank=True,
    )
    customer_kyc = models.ForeignKey(
        CustomerKYC, on_delete=models.PROTECT, related_name="verifications"
    )
    requested_by = models.ForeignKey(
        Membership, on_delete=models.PROTECT, related_name="kyc_requests"
    )
    retry_of = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        related_name="retries",
        null=True,
        blank=True,
    )
    reviewed_by = models.ForeignKey(
        Membership,
        on_delete=models.PROTECT,
        related_name="kyc_reviews",
        null=True,
        blank=True,
    )

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["customer_kyc", "verification_type", "status"],
                name="kyc_customer_type_status",
            )
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["customer_kyc", "verification_type", "document_digest"],
                condition=models.Q(status__in=["pending", "verified"]),
                name="kyc_active_doc_once",
            )
        ]


class KYCProviderResponse(models.Model):
    provider = models.CharField(max_length=30, default="sandbox")
    http_status = models.PositiveSmallIntegerField(null=True, blank=True)
    transaction_id = models.CharField(max_length=100, blank=True)
    sanitized_response = models.JSONField(blank=True, default=dict)
    received_at = models.DateTimeField(auto_now_add=True)
    verification = models.ForeignKey(
        KYCVerification, on_delete=models.PROTECT, related_name="provider_responses"
    )


class KYCAuditLog(models.Model):
    actor = models.CharField(max_length=80)
    action = models.CharField(max_length=60)
    details = models.JSONField(blank=True, default=dict)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    customer_kyc = models.ForeignKey(
        CustomerKYC, on_delete=models.PROTECT, related_name="audit_logs"
    )
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    verification = models.ForeignKey(
        KYCVerification,
        on_delete=models.PROTECT,
        related_name="audit_logs",
        null=True,
        blank=True,
    )

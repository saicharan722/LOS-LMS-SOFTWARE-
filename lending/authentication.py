"""Django session authentication, optional email OTP and single-use recovery keys."""

import re
import hashlib
import hmac
import secrets
import uuid
from datetime import timedelta
from django.conf import settings
from django.contrib.auth import get_user_model, login, logout
from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.utils import timezone
from .models import (
    Workspace,
    Membership,
    Challenge,
    PanIdentity,
    PanCheckChallenge,
    SalesLead,
)
from .models import EmployeeInvitation
from . import access
from .domain import require, string, ref, profile, fixture, scope, LIVE_ID, DomainError

User = get_user_model()


def pan_digest(value):
    key = getattr(settings, "PAN_LOOKUP_KEY", "") or settings.SECRET_KEY
    return hmac.new(
        key.encode("utf-8"), value.encode("ascii"), hashlib.sha256
    ).hexdigest()


ROLE_CODES = {
    "Customer": "customer",
    "Loan Officer": "loan_officer",
    "Credit Manager": "credit_manager",
    "Finance Manager": "finance_manager",
    "Administrator": "administrator",
    "Super Administrator": "super_administrator",
    "System Administrator": "system_administrator",
    "Branch Manager": "branch_manager",
    "Customer Support Executive": "customer_support_executive",
    "Sales Officer": "sales_officer",
    "Collection Manager": "collection_manager",
    "CFO": "cfo",
    "Accounts Manager": "accounts_manager",
    "Accounts Executive": "accounts_executive",
    "Accounts Payable Executive": "accounts_payable_executive",
    "Accounts Receivable Executive": "accounts_receivable_executive",
    "Treasury Manager": "treasury_manager",
    "Budget Manager": "budget_manager",
    "Internal Auditor": "internal_auditor",
    "Audit Manager": "audit_manager",
    "Compliance Officer": "compliance_officer",
}
FINANCE_AUDIT_PORTAL_ROLES = {
    ROLE_CODES[role] for role in access.FDA_ROLE_NAMES
}


def normalize_role(value):
    value = str(value or "").strip()
    if value == "finance_audit":
        return value
    if value in ROLE_CODES:
        return ROLE_CODES[value]
    if value in ROLE_CODES.values():
        return value
    return ""


def profile_role_code(profile_value):
    role = str(profile_value or "").strip()
    return normalize_role(role)


def role_matches_portal(profile_value, portal_role):
    profile_code = profile_role_code(profile_value)
    if portal_role == "finance_audit":
        return profile_code in FINANCE_AUDIT_PORTAL_ROLES
    return profile_code == portal_role


ROLE_DISPLAY = {code: name for name, code in ROLE_CODES.items()}


def recovery_matches(raw, encoded):
    if encoded.startswith("imported_sha256$"):
        return hmac.compare_digest(
            hashlib.sha256(raw.encode()).hexdigest(), encoded.split("$", 1)[1]
        )
    return check_password(raw, encoded)


def password_policy(password):
    require(
        len(password) >= 10
        and re.search(r"[a-zA-Z]", password)
        and re.search(r"\d", password),
        "Use at least 10 characters with a letter and number.",
    )
    try:
        validate_password(password)
    except ValidationError as e:
        raise DomainError(" ".join(e.messages))


def create_credentials(w, p, password):
    password_policy(password)
    require(
        not User.objects.filter(username=p["email"]).exists(),
        "This email already has an account.",
    )
    user = User.objects.create_user(
        username=p["email"], email=p["email"], password=password, first_name=p["name"]
    )
    recovery = secrets.token_hex(16)
    membership = Membership.objects.create(
        user=user, workspace=w, actor=p["id"], recovery_hash=make_password(recovery)
    )
    return membership, recovery


def establish(request, m):
    p = next((x for x in m.workspace.data["profiles"] if x["id"] == m.actor), None)
    require(p and p["active"] and m.user.is_active, "This account is inactive.", 403)
    login(request, m.user, backend="django.contrib.auth.backends.ModelBackend")
    request.session.pop("demo_workspace", None)
    request.session.pop("demo_actor", None)
    request.session.pop("lendora_stepup_challenge", None)
    request.session["membership_version"] = m.session_version
    return scope(m.workspace, m.actor)


def otp(m):
    require(
        settings.EMAIL_HOST,
        "Email delivery is not configured. Use your password or saved recovery key.",
        503,
    )
    code = str(secrets.randbelow(900000) + 100000)
    c = Challenge.objects.create(
        membership=m,
        digest=make_password(code),
        expires=timezone.now() + timedelta(minutes=10),
    )
    send_mail(
        "Your Lendora verification code",
        f"Your single-use code is {code}. It expires in 10 minutes. Do not share it.",
        settings.DEFAULT_FROM_EMAIL,
        [m.user.email],
        fail_silently=False,
    )
    return dict(
        challenge=str(c.id),
        message="A six-digit verification code has been sent to your email.",
    )


def authentication(request, action, b):
    # In multi-worker deployments configure a shared Redis/Memcached Django cache.
    key = "lendora-auth:" + request.META.get("REMOTE_ADDR", "local")
    cache.add(key, 0, 600)
    require(cache.incr(key) <= 50, "Too many attempts. Try again in 10 minutes.", 429)
    email, password = (
        string(b.get("email"), 254).lower(),
        string(b.get("password"), 200),
    )
    if action == "logout":
        logout(request)
        return {"loggedOut": True}
    if action == "register":
        require(
            re.match(r"^[^\s@]+@[^\s@]+\.[^\s@]+$", email),
            "Enter a valid email address.",
        )
        require(len(string(b.get("name"), 80)) >= 2, "Enter your full name.")
        if "confirm_password" in b:
            require(
                b["confirm_password"] == password,
                "Password and confirm password do not match.",
                400,
            )
        role_code = normalize_role(b.get("role") or "customer")
        require(role_code, "Choose a valid portal role.", 400)
        require(
            role_code not in FINANCE_AUDIT_PORTAL_ROLES,
            "Finance and Audit employees must register through the approved Finance & Audit Portal.",
            403,
        )
        require(
            role_code not in ("super_administrator", "system_administrator"),
            "Super Administrator and System Administrator accounts cannot be self-registered.",
            403,
        )
        pan = string(b.get("pan"), 24).upper()
        pan_token = b.get("pan_verification_token")
        dob = b.get("date_of_birth")
        address = string(b.get("address"), 500)
        customer_type = string(b.get("customer_type"), 20)
        if role_code == "customer":
            require(
                re.fullmatch(r"[A-Z]{5}\d{4}[A-Z]", pan),
                "Enter a valid PAN number.",
                400,
            )
            require(
                dob and dob < timezone.localdate(),
                "Enter a valid date of birth.",
                400,
            )
            age = timezone.localdate().year - dob.year - (
                (timezone.localdate().month, timezone.localdate().day)
                < (dob.month, dob.day)
            )
            require(age >= 18, "Customer registration requires an adult.", 400)
            require(bool(address), "Enter your residential address.", 400)
            require(
                customer_type in ("Individual", "Business"),
                "Choose a valid customer type.",
                400,
            )
            mobile = re.sub(r"[\s()+-]", "", string(b.get("mobile"), 24))
            require(
                re.fullmatch(r"[6-9]\d{9}", mobile),
                "Enter a valid mobile number.",
                400,
            )
        try:
            with transaction.atomic():
                if role_code == "customer":
                    digest = pan_digest(pan)
                    challenge = (
                        PanCheckChallenge.objects.select_for_update()
                        .filter(
                            id=pan_token,
                            pan_digest=digest,
                            email=email,
                            verified_at__isnull=False,
                            used_at__isnull=True,
                            expires__gt=timezone.now(),
                        )
                        .first()
                    )
                    require(
                        challenge is not None,
                        "Verify your PAN by email before creating an account.",
                        403,
                    )
                    require(
                        not PanIdentity.objects.filter(
                            pan_digest=digest,
                            membership__workspace__demo=False,
                        ).exists(),
                        "This PAN is already registered. Use your existing account or contact Customer Support.",
                        409,
                    )
                    require(
                        not SalesLead.objects.filter(
                            pan_lookup=digest, workspace__demo=False
                        ).exists(),
                        "This PAN is associated with an existing application. Contact Customer Support for a review.",
                        409,
                    )
                    w, _ = Workspace.objects.get_or_create(
                        id=LIVE_ID, defaults={"data": fixture(False)}
                    )
                    w = Workspace.objects.select_for_update().get(id=w.pk)
                    from .rest.lenders import seed_lender_catalog
                    seed_lender_catalog(w)
                    p = profile(ref("CUS"), string(b["name"], 80), email)
                    p.update(
                        mobile=re.sub(r"[\s()+-]", "", string(b.get("mobile"), 24)),
                        dateOfBirth=dob.isoformat(),
                        address=address,
                        customerType=customer_type,
                    )
                else:
                    w, _ = Workspace.objects.get_or_create(
                        id=LIVE_ID, defaults={"data": fixture(False)}
                    )
                    w = Workspace.objects.select_for_update().get(id=w.pk)
                    from .rest.lenders import seed_lender_catalog
                    seed_lender_catalog(w)
                    p = profile(
                        ref("EMP"),
                        string(b["name"], 80),
                        email,
                        ROLE_DISPLAY[role_code],
                    )
                    access.ensure(w.data, w.demo)
                    branch = string(b.get("branch"), 80)
                    if role_code == "branch_manager":
                        branch = access.default_branch(w.data, p.get("branch", ""))
                        require(
                            branch,
                            "Configure an active branch before registering a Branch Manager.",
                            400,
                        )
                    p.update(
                        employeeId=string(b.get("employee_id"), 80),
                        institutionCode="POTLA-DEMO-001",
                        mobile=string(b.get("mobile"), 24),
                        branch=branch,
                        department=string(b.get("department"), 80),
                        active=True,
                        verified=False,
                    )
                m, recovery = create_credentials(w, p, password)
                if role_code == "customer":
                    PanIdentity.objects.create(pan_digest=digest, membership=m)
                    challenge.used_at = timezone.now()
                    challenge.save(update_fields=["used_at"])
                w.data["profiles"].append(p)
                w.save(update_fields=["data"])
                m.workspace = w
        except IntegrityError:
            if role_code == "customer":
                raise DomainError(
                    "This PAN is already registered. Use your existing account or contact Customer Support.",
                    409,
                )
            raise
        if settings.REQUIRE_EMAIL_MFA:
            logout(request)
            return dict(
                recovery=recovery,
                requiresSignIn=True,
                message="Account created. Save your recovery key, then sign in with your password and email code.",
            )
        return dict(
            data=establish(request, m),
            recovery=recovery,
            message="Your account is ready.",
        )
    if action == "verify_otp":
        with transaction.atomic():
            c = (
                Challenge.objects.select_for_update()
                .filter(id=b.get("challenge"))
                .first()
            )
            require(
                c and c.expires > timezone.now() and c.attempts < 5,
                "Code expired. Request a new one.",
            )
            if settings.REQUIRE_EMAIL_MFA:
                require(
                    request.session.get("lendora_stepup_challenge") == str(c.id),
                    "Complete sign-in in the browser where you entered your password.",
                    403,
                )
            if not re.fullmatch(
                r"\d{6}", string(b.get("code"), 20)
            ) or not check_password(string(b.get("code"), 6), c.digest):
                c.attempts += 1
                c.save(update_fields=["attempts"])
                return dict(error="Incorrect verification code.")
            m = c.membership
            w = Workspace.objects.select_for_update().get(pk=m.workspace_id)
            profile_record = next(p for p in w.data["profiles"] if p["id"] == m.actor)
            selected_role = normalize_role(b.get("role"))
            require(
                not selected_role
                or role_matches_portal(profile_record["role"], selected_role),
                "This account does not belong to the selected portal.",
                403,
            )
            profile_record["verified"] = True
            w.save(update_fields=["data"])
            m.workspace = w
            c.delete()
            return dict(data=establish(request, m), message="Your email is verified.")
    m = (
        Membership.objects.select_related("user", "workspace")
        .filter(user__username=email)
        .first()
    )
    if not m and action in ("login","request_otp","reset"):
        for candidate in Membership.objects.select_related("user","workspace").all().iterator():
            profile_record = next(
                (p for p in candidate.workspace.data.get("profiles", []) if p["id"] == candidate.actor),
                None,
            )
            if profile_record and str(profile_record.get("mobile","")).replace(" ","") == email:
                m = candidate
                break
    selected_role = normalize_role(b.get("role"))
    if m and selected_role:
        profile_record = next(
            (p for p in m.workspace.data.get("profiles", []) if p["id"] == m.actor),
            None,
        )
        require(
            profile_record
            and role_matches_portal(profile_record["role"], selected_role),
            "This account does not belong to the selected portal.",
            403,
        )
        if b.get("institution_code"):
            require(
                str(b["institution_code"]).upper() in (
                    "POTLA-DEMO-001",
                    str(profile_record.get("institutionCode", "")).upper(),
                ),
                "The institution code is not authorized for this account.",
                403,
            )
        if b.get("employee_id") and profile_record.get("employeeId"):
            require(
                str(b["employee_id"]).strip().upper()
                == str(profile_record["employeeId"]).strip().upper(),
                "The employee ID is not authorized for this account.",
                403,
            )
    if action == "request_otp":
        require(
            not settings.REQUIRE_EMAIL_MFA,
            "This institution requires multi-factor sign-in. Enter your password first, then verify your email code.",
            403,
        )
        return (
            otp(m)
            if m
            else dict(
                challenge=str(uuid.uuid4()),
                message="If this account exists, a code has been sent.",
            )
        )
    if action == "reset":
        require(
            m and recovery_matches(string(b.get("recovery")), m.recovery_hash),
            "The recovery details are incorrect.",
        )
        if "confirm_password" in b:
            require(
                b["confirm_password"] == password,
                "Password and confirm password do not match.",
                400,
            )
        password_policy(password)
        recovery = secrets.token_hex(16)
        with transaction.atomic():
            m = Membership.objects.select_for_update().get(pk=m.pk)
            require(
                recovery_matches(string(b.get("recovery")), m.recovery_hash),
                "This recovery key has already been used.",
            )
            Challenge.objects.filter(membership=m).delete()
            m.user.set_password(password)
            m.user.save(update_fields=["password"])
            m.recovery_hash = make_password(recovery)
            m.failures = 0
            m.locked_until = None
            m.session_version += 1
            m.save()
        return dict(
            recovery=recovery, message="Password reset. Save your new recovery key."
        )
    require(action == "login", "Unknown sign-in operation.")
    require(
        m and (not m.locked_until or m.locked_until <= timezone.now()),
        (
            (
                "Finance & Audit access requires authorized account approval. "
                "If your registration is pending, wait for approval; otherwise "
                "check your credentials or contact your administrator."
                if m is None
                else "Unable to sign in. Check your credentials or contact your administrator."
            )
            if selected_role == "finance_audit"
            else "Invalid credentials or account temporarily locked."
        ),
        401,
    )
    if not m.user.check_password(password):
        m.failures += 1
        if m.failures >= 5:
            m.locked_until = timezone.now() + timedelta(minutes=15)
        m.save(update_fields=["failures", "locked_until"])
        raise DomainError("Invalid email or password.", 401)
    m.failures = 0
    m.locked_until = None
    m.save(update_fields=["failures", "locked_until"])
    if settings.REQUIRE_EMAIL_MFA:
        response = otp(m)
        request.session["lendora_stepup_challenge"] = response["challenge"]
        return response
    return dict(data=establish(request, m), message="You are signed in.")

"""Lending rules shared by customer, officer, credit, and administration views."""

import base64
import calendar
import copy
import hashlib
import json
import math
import re
import secrets
from datetime import datetime, timedelta, timezone
from django.conf import settings
from django.db import transaction
from .models import Workspace, PrivateDocument, AuditEvent, SalesLead

ROLES = (
    "Customer",
    "Loan Officer",
    "Credit Manager",
    "Administrator",
    "Finance Manager",
    "Sales Officer",
)
STAGES = [
    "Submitted",
    "Document verification",
    "KYC verification",
    "Credit assessment",
    "Eligibility assessment",
    "Awaiting decision",
    "Approved",
    "Sanctioned",
    "Accepted",
    "Disbursed",
]
DOC_TYPES = [
    "PAN",
    "Identity proof",
    "Address proof",
    "Salary slip",
    "Bank statement",
    "Income tax return",
    "Business proof",
    "Vehicle quotation",
    "Proforma invoice",
    "RC",
    "Insurance",
    "Used vehicle valuation",
    "Dealer documents",
    "Co-applicant documents",
]
AUTO_PRODUCT_TYPES = [
    "New Car Loan",
    "Used Car Loan",
    "Two-Wheeler Loan",
    "Commercial Vehicle Loan",
    "Electric Vehicle Loan",
    "Taxi and Cab Loan",
    "Fleet Finance",
    "Tractor Loan",
    "Construction Equipment Loan",
    "Loan Against Car",
    "Used Vehicle Refinance",
    "Automobile Loan Balance Transfer",
]
LIVE_ID = "00000000-0000-4000-8000-000000000001"


class DomainError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def require(value, message, status=400):
    if not value:
        raise DomainError(message, status)


def now(days=0):
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


def ref(prefix):
    return f"{prefix}-{secrets.token_hex(4).upper()}"


def string(value, limit=1000):
    return str(value or "").strip()[:limit]


def number(value, lo, hi, name):
    try:
        n = float(value)
    except (TypeError, ValueError):
        n = math.nan
    require(
        math.isfinite(n) and lo <= n <= hi, f"{name} must be between {lo:g} and {hi:g}."
    )
    return int(n) if n.is_integer() else n


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def emi(amount, rate, term):
    r = rate / 1200
    return round(amount * r / (1 - (1 + r) ** -term) if r else amount / term)


def fixture(demo=True):
    data = json.loads(
        (settings.BASE_DIR / "fixtures" / "workspace.json")
        .read_text(encoding="utf-8-sig")
    )
    if not demo:
        from .finance import empty_book

        data["finance"] = empty_book()
        for key in (
            "profiles",
            "applications",
            "payments",
            "documents",
            "tickets",
            "notices",
            "audit",
        ):
            data[key] = []
    else:
        # Preserve all relative dates when the project is run on another day.
        anchor = datetime.fromisoformat(
            data["notices"][1]["date"].replace("Z", "+00:00")
        )
        delta = datetime.now(timezone.utc) - anchor

        def shift(value):
            if isinstance(value, list):
                return [shift(x) for x in value]
            if isinstance(value, dict):
                return {k: shift(v) for k, v in value.items()}
            if isinstance(value, str) and re.match(r"^\d{4}-\d\d-\d\dT", value):
                return (
                    datetime.fromisoformat(value.replace("Z", "+00:00")) + delta
                ).isoformat()
            if isinstance(value, str) and re.fullmatch(r"\d{4}-\d\d-\d\d", value):
                return (
                    datetime.fromisoformat(value).date()
                    + (datetime.now(timezone.utc).date() - anchor.date())
                ).isoformat()
            return value

        data = shift(data)
    return data


def profile(pid, name, email, role="Customer"):
    return dict(
        id=pid,
        name=name,
        email=email,
        mobile="",
        address="",
        employer="",
        employment="Salaried",
        income=0,
        obligations=0,
        creditScore=0,
        kyc="Not verified",
        role=role,
        active=True,
        branch="Hyderabad",
        verified=False,
    )


def scope(workspace, actor):
    from .finance import ensure_book, scope_finance, visible_notice

    d = copy.deepcopy(workspace.data)
    from . import access

    access.ensure(d, workspace.demo)
    book = ensure_book(d, workspace.demo)
    p = next((p for p in d["profiles"] if p["id"] == actor), None)
    require(p and p["active"], "Account inactive or session expired.", 403)
    staff = p["role"] != "Customer"
    if not staff:
        d["profiles"] = [p]
        for key in ("documents", "payments", "applications", "tickets"):
            d[key] = [x for x in d[key] if x["owner"] == actor]
        for a in d["applications"]:
            a["history"] = [h for h in a["history"] if not h.get("internal")]
        d["audit"] = []
    canonical = {**p, "role": access.template_role(d, p)}
    if canonical["role"] != "Administrator":
        d["products"] = [v for v in d["products"] if v["active"]]
    d["notices"] = [n for n in d["notices"] if visible_notice(n["owner"], p)]
    scope_finance(d, canonical, book)
    return {**d, "me": p, "role": p["role"], "demo": workspace.demo}


def sales_application_access(workspace, actor, employee, application, profiles):
    if application.get("salesOfficer") == actor:
        return True

    lead_id = str(application.get("salesLeadId") or "")
    lead_queryset = SalesLead.objects.filter(workspace=workspace)
    origin_lead = None
    if lead_id.isdigit():
        origin_lead = lead_queryset.filter(pk=int(lead_id)).first()
    if not origin_lead:
        origin_lead = lead_queryset.filter(
            application_reference=application["id"]
        ).first()
    sales_branch = str(employee.get("branch") or "").strip().casefold()
    application_branch = str(application.get("branch") or "").strip().casefold()
    if sales_branch and application_branch == sales_branch:
        return True

    if not origin_lead:
        owner_profile = next(
            (
                person
                for person in profiles
                if person.get("id") == application.get("owner")
            ),
            {},
        )
        customer_branch = str(owner_profile.get("branch") or "").strip().casefold()
        return bool(
            sales_branch and customer_branch and customer_branch == sales_branch
        )

    if origin_lead.sales_officer == actor:
        return True

    origin_profile = next(
        (
            person
            for person in profiles
            if person.get("id") == origin_lead.sales_officer
        ),
        {},
    )
    origin_branch = str(origin_profile.get("branch") or "").strip().casefold()
    return bool(sales_branch and origin_branch and sales_branch == origin_branch)


def identity(request, create=False):
    if getattr(request, "lending_identity", None):
        return request.lending_identity
    if request.user.is_authenticated:
        from .models import Membership

        m = Membership.objects.filter(user=request.user).first()
        require(
            m and request.session.get("membership_version") == m.session_version,
            "Sign in again to continue.",
            401,
        )
        return m.workspace_id, m.actor
    if request.session.get("demo_workspace"):
        w = Workspace.objects.filter(
            id=request.session["demo_workspace"], demo=True
        ).first()
        if w:
            return w.pk, request.session.get("demo_actor", "customer-demo")
    require(create and settings.DEMO_ENABLED, "A secure session is required.", 401)
    w = Workspace.objects.create(demo=True, data=fixture())
    try:
        from .rest.lenders import seed_lender_catalog
        seed_lender_catalog(w)
    except ImportError:
        pass
    request.session["demo_workspace"], request.session["demo_actor"] = (
        str(w.pk),
        "customer-demo",
    )
    return w.pk, "customer-demo"


@transaction.atomic
def operate(request, action, b, application_reference=None):
    wid, actor = identity(request)
    w = Workspace.objects.select_for_update().get(pk=wid)
    from . import finance

    d = w.data
    finance.ensure_book(d, w.demo)
    me = next((p for p in d["profiles"] if p["id"] == actor), None)
    require(me and me["active"], "Access denied.", 403)
    from . import access

    access.ensure(d, w.demo)
    if action in access.ACTION:
        access.authorize(d, actor, access.ACTION[action])
    role, before = access.template_role(d, me), digest(d)
    target, note, message, extra = (
        string(b.get("id"), 90),
        string(b.get("note")),
        "Changes saved.",
        {},
    )

    def allow(*roles):
        require(role in roles, "Your role cannot perform this operation.", 403)

    def find(key, identifier):
        row = next((x for x in d[key] if x["id"] == identifier), None)
        require(
            row and (role != "Customer" or row.get("owner", actor) == actor),
            "Record not found.",
            404,
        )
        return row

    def notice(owner, title, text, page):
        d["notices"].insert(
            0,
            dict(
                id=ref("NT"),
                owner=owner,
                title=title,
                text=text,
                date=now(),
                read=False,
                page=page,
            ),
        )

    def history(a, label, text, internal=False):
        a["updated"] = now()
        a["history"].append(
            dict(
                date=now(), action=label, actor=me["name"], note=text, internal=internal
            )
        )
        if a.get("salesOfficer"):
            notice(
                a["salesOfficer"],
                "Application status update",
                f'{a["id"]} · {label}',
                "Applications",
            )

    if role == "Finance Manager":
        require(
            action != "disburse",
            "Finance Managers prepare disbursement cases; Branch Managers hold approval authority.",
            403,
        )
        require(
            action in finance.ALLOWED,
            "Finance staff cannot change credit decisions, KYC, or system configuration.",
            403,
        )
    if action == "disburse":
        require(
            False,
            "Direct disbursement posting is disabled. Use the Branch Manager disbursement approval and configured payment execution workflow.",
            410,
        )
    if action in finance.COMMANDS:
        target, note, message, extra = finance.operate_finance(
            w, {**me, "role": role}, action, b
        )
    elif action == "switch_role":
        require(
            w.demo and not request.user.is_authenticated,
            "Role switching is limited to private demos.",
            403,
        )
        p = next(
            (p for p in d["profiles"] if p["role"] == b.get("role") and p["active"]),
            None,
        )
        require(p, "Workspace unavailable.")
        actor = request.session["demo_actor"] = p["id"]
        message = f"Switched to {p['role'].lower()} workspace."
    elif action == "profile":
        require(len(string(b.get("name"))) >= 2, "Enter your full name.")
        if string(b.get("mobile"), 24) != me.get("mobile", ""):
            me["mobileVerified"] = False
        for key, limit in [
            ("name", 80),
            ("mobile", 24),
            ("address", 300),
            ("employer", 120),
            ("employment", 40),
        ]:
            me[key] = string(b.get(key), limit)
        for key in ("income", "obligations"):
            me[key] = number(b.get(key, 0), 0, 100000000, key)
        target, message = actor, "Profile updated."
    elif action == "apply":
        allow("Customer", "Sales Officer")
        customer_id = actor
        lead = None
        if role == "Sales Officer":
            lead = SalesLead.objects.select_for_update().filter(
                workspace=w,
                pk=b.get("salesLeadId"),
                sales_officer=actor,
                application_reference="",
            ).first()
            require(lead, "A valid, unconverted lead is required.", 404)
            customer_id = lead.customer_profile
            require(
                customer_id
                and any(p["id"] == customer_id and p["role"] == "Customer" for p in d["profiles"]),
                "The lead must have a customer profile before conversion.",
            )
        p = find("products", b.get("product"))
        customer = next(
            (person for person in d["profiles"] if person["id"] == customer_id),
            me,
        )
        require(
            p["active"]
            and p["category"] == "POTLA Auto Loan"
            and b.get("consent") is True,
            "Select an active product and accept the declaration.",
        )
        amount = number(b.get("amount"), p["min"], p["max"], "Amount")
        term = int(number(b.get("tenure"), p["minTerm"], p["maxTerm"], "Tenure"))
        require(len(string(b.get("employer"))) >= 2, "Enter your employer or business.")
        target = application_reference or ref("LN")
        a = dict(
            id=target,
            fee=p["fee"],
            propertyValue=0,
            vehicleCategory=p.get("productType", ""),
            downPayment=number(b.get("downPayment", 0), 0, p["max"], "Down payment"),
            owner=customer_id,
            branch=string(me.get("branch") or customer.get("branch"), 80),
            product=p["name"],
            category=p["category"],
            amount=amount,
            tenure=term,
            rate=p["rate"],
            stage="Submitted",
            date=now(),
            updated=now(),
            income=number(b.get("income"), 1, 100000000, "Income"),
            obligations=number(b.get("obligations", 0), 0, 100000000, "Obligations"),
            score=customer.get("creditScore", 0),
            employment=string(b.get("employment"), 40),
            employer=string(b.get("employer"), 120),
            outstanding=0,
            emi=emi(amount, p["rate"], term),
            due=now(30),
            autopay=False,
            priority="Normal",
            officer="Unassigned",
            recommended=0,
            purpose=string(b.get("purpose")),
            personalDetails={
                "fatherName": string(b.get("fatherName"), 120),
                "dateOfBirth": string(b.get("dateOfBirth"), 20),
                "gender": string(b.get("gender"), 20),
                "maritalStatus": string(b.get("maritalStatus"), 20),
                "alternateMobile": string(b.get("alternateMobile"), 24),
                "panNumber": string(b.get("panNumber"), 10).upper(),
                "residentialAddress": string(b.get("residentialAddress"), 500),
                "state": string(b.get("state"), 80),
                "district": string(b.get("district"), 100),
                "city": string(b.get("city"), 100),
                "pincode": string(b.get("pincode"), 6),
                "coApplicantRequired": string(b.get("coApplicantRequired"), 10),
                "guarantorRequired": string(b.get("guarantorRequired"), 10),
            },
            vehicleDetails={
                "condition": string(b.get("vehicleCondition"), 20),
                "category": string(b.get("vehicleCategory"), 60),
                "manufacturer": string(b.get("vehicleManufacturer"), 100),
                "model": string(b.get("vehicleModel"), 100),
                "variant": string(b.get("vehicleVariant"), 100),
                "registrationNumber": string(b.get("vehicleRegistration"), 32),
            },
            history=[],
        )
        if lead:
            a["salesOfficer"] = actor
            a["salesLeadId"] = str(lead.pk)
            a["personalDetails"] = {
                "dateOfBirth": lead.date_of_birth.isoformat() if lead.date_of_birth else "",
                "panLast4": lead.pan_last4,
                "aadhaarLast4": lead.aadhaar_last4,
                "mobile": lead.mobile,
                "email": lead.email,
                "address": lead.address,
            }
            a["vehicleDetails"] = {
                "type": lead.vehicle_type,
                "manufacturer": lead.manufacturer,
                "model": lead.vehicle_model,
                "variant": lead.variant,
                "condition": lead.vehicle_condition,
                "registration": lead.vehicle_registration,
                "onRoadPrice": str(lead.on_road_price),
                "dealer": lead.dealer.name if lead.dealer_id else lead.dealer_name,
            }
            a["requestedLoan"] = {
                "amount": str(amount),
                "downPayment": str(lead.down_payment),
                "tenure": term,
                "interestRate": str(p["rate"]),
                "processingFeePercent": str(p["fee"]),
                "emiEstimate": str(emi(amount, p["rate"], term)),
                "purpose": string(b.get("purpose")),
            }
            lead.status = "converted"
            lead.application_reference = target
            lead.save(update_fields=["status", "application_reference", "updated_at"])
        history(a, "Application submitted", "Your application has been received.")
        d["applications"].insert(0, a)
        notice(
            "staff",
            "New loan application",
            f"{me['name']} submitted {target}.",
            "Applications",
        )
        notice(
            actor,
            "Application submitted",
            f"Your reference is {target}.",
            "My applications",
        )
        extra["reference"], message = target, "Your application has been submitted."
    elif action in (
        "process",
        "decision",
        "accept",
        "sanction",
        "disburse",
        "resubmit",
        "note",
        "assign",
    ):
        a = find("applications", target)
        if action == "note":
            allow("Loan Officer", "Credit Manager", "Administrator", "Sales Officer")
            if role == "Sales Officer":
                require(
                    a.get("salesOfficer") == actor,
                    "Application not found.",
                    404,
                )
            require(len(note) >= 2, "Enter a review note.")
            history(a, "Internal review note", note, True)
        elif action == "assign":
            allow("Loan Officer", "Administrator")
            require(
                any(
                    p["role"] == "Loan Officer"
                    and p["active"]
                    and p["name"] == b.get("officer")
                    for p in d["profiles"]
                ),
                "Choose an active loan officer.",
            )
            require(
                b.get("priority") in ["Normal", "High", "Urgent"], "Choose a priority."
            )
            a["priority"], a["officer"] = b["priority"], b["officer"]
            history(
                a, "Application assigned", a["officer"] + " · " + a["priority"], True
            )
        else:
            if action == "process":
                allow("Loan Officer", "Administrator")
                require(
                    a["stage"] in STAGES[:5] + ["Returned"],
                    "This stage cannot be processed.",
                )
                if a["stage"] == "Document verification":
                    docs = [x for x in d["documents"] if x["app"] == target]
                    require(
                        docs and all(x["status"] == "Verified" for x in docs),
                        "Verify the uploaded documents first.",
                    )
                if a["stage"] == "KYC verification":
                    find("profiles", a["owner"])["kyc"] = "Verified"
                if b.get("score"):
                    a["score"] = number(b["score"], 300, 900, "Credit score")
                a["recommended"] = number(
                    b.get("recommended") or a["amount"],
                    1,
                    a["amount"],
                    "Recommended amount",
                )
                a["stage"] = (
                    "Document verification"
                    if a["stage"] == "Returned"
                    else STAGES[STAGES.index(a["stage"]) + 1]
                )
            elif action == "decision":
                allow("Credit Manager", "Administrator")
                require(
                    a["stage"] in STAGES[3:6],
                    "This application is not awaiting a credit decision.",
                )
                require(
                    b.get("decision") in ["Approved", "Rejected", "Returned"]
                    and len(note) >= 4,
                    "Choose a decision and enter your rationale.",
                )
                if b["decision"] == "Approved":
                    require(
                        b.get("amount") and b.get("rate") and b.get("tenure"),
                        "Enter approved amount, rate and tenure.",
                    )
                    a["recommended"] = number(
                        b.get("amount") or a["amount"],
                        1,
                        a["amount"],
                        "Approved amount",
                    )
                    a["rate"] = number(
                        b.get("rate") or a["rate"], 0.1, 48, "Interest rate"
                    )
                    a["tenure"] = int(
                        number(b.get("tenure") or a["tenure"], 1, 360, "Tenure")
                    )
                    a["emi"] = emi(a["recommended"], a["rate"], a["tenure"])
                a["stage"] = b["decision"]
                if b["decision"] == "Approved":
                    from .customer_notifications import queue_customer_email

                    queue_customer_email(
                        workspace=w,
                        recipient_actor=a["owner"],
                        event_key=f"application-approved-{target}",
                        event_type="application_approved",
                        subject="POTLA FINANCE SOLUTIONS – Loan Application Approved",
                        template_name="application_approved",
                        context={
                            "application_reference": target,
                            "approved_amount": str(a["recommended"]),
                            "interest_rate": str(a["rate"]),
                            "tenure_months": a["tenure"],
                            "event_date": datetime.now(timezone.utc).strftime(
                                "%d %B %Y, %I:%M %p UTC"
                            ),
                        },
                    )
            elif action == "sanction":
                allow("Credit Manager", "Administrator")
                approved_history = any(
                    item.get("action") in ("Approved", "Sanctioned")
                    for item in a.get("history", [])
                )
                require(
                    a["stage"] in ("Approved", "Sanctioned")
                    or approved_history,
                    "Approval required.",
                )
                terms = string(
                    b.get("terms"),
                    4000,
                ) or "Monthly reducing-balance instalments. Disbursement requires customer acceptance and verified bank settlement."
                a["stage"] = "Sanctioned"
                a["sanctionTerms"] = terms
                a["sanctionExpires"] = (
                    datetime.now(timezone.utc).date() + timedelta(days=30)
                ).isoformat()
            elif action == "accept":
                allow("Customer")
                require(
                    not a.get("sanctionExpires")
                    or a["sanctionExpires"]
                    >= datetime.now(timezone.utc).date().isoformat(),
                    "This sanction has expired. Contact your lending team for a new offer.",
                )
                require(
                    a["stage"] == "Sanctioned", "A current sanction letter is required."
                )
                a["stage"] = "Accepted"
                notice(
                    "finance",
                    "Ready for disbursement",
                    a["id"] + ": the customer accepted the sanctioned terms.",
                    "Disbursements",
                )
            elif action == "disburse":
                rid, note = finance.post_disbursement(
                    d, a, {**me, "role": role}, b, w.demo
                )
                extra["reference"] = rid
                if not w.demo:
                    disbursement = next(
                        item
                        for item in d["finance"]["disbursements"]
                        if item["id"] == rid
                    )
                    from .customer_notifications import queue_customer_email

                    queue_customer_email(
                        workspace=w,
                        recipient_actor=a["owner"],
                        event_key=f"legacy-loan-disbursed-{rid}",
                        event_type="loan_disbursed",
                        subject="POTLA FINANCE SOLUTIONS – Loan Disbursed Successfully",
                        template_name="loan_disbursed",
                        context={
                            "application_reference": target,
                            "disbursement_amount": str(disbursement["amount"]),
                            "loan_account_number": "",
                            "disbursement_reference": disbursement["reference"],
                            "event_date": disbursement["settledOn"],
                        },
                    )
            elif action == "resubmit":
                allow("Customer", "Sales Officer")
                if role == "Sales Officer":
                    require(
                        a.get("salesOfficer") == actor,
                        "Application not found.",
                        404,
                    )
                require(
                    a["stage"] == "Returned",
                    "Only returned applications can be resubmitted.",
                )
                a["stage"] = "Submitted"
            history(a, a["stage"], note or "Application processing stage updated.")
            notice(
                a["owner"],
                "Application status updated",
                f"{a['product']}: {a['stage']}.",
                "My applications",
            )
            message = "Application updated: " + a["stage"] + "."
    elif action == "pay":
        allow("Customer")
        a = find("applications", target)
        require(w.demo, "Connect a payment provider before collecting real money.")
        require(
            a["stage"] == "Disbursed" and a["outstanding"] > 0, "No instalment is due."
        )
        require(b.get("due") == a["due"], "This instalment has already been paid.")
        interest = round(a["outstanding"] * a["rate"] / 1200)
        amount = min(a["emi"], a["outstanding"] + interest)
        principal = amount - interest
        require(principal > 0, "The repayment schedule needs review.")
        a["outstanding"] = max(0, a["outstanding"] - principal)
        due = datetime.fromisoformat(a["due"].replace("Z", "+00:00"))
        month = due.month % 12 + 1
        year = due.year + (due.month == 12)
        a["due"] = due.replace(
            year=year,
            month=month,
            day=min(due.day, calendar.monthrange(year, month)[1]),
        ).isoformat()
        if a["outstanding"] == 0:
            a["stage"] = "Repaid"
        target = ref("TXN")
        d["payments"].insert(
            0,
            dict(
                id=target,
                app=a["id"],
                owner=actor,
                product=a["product"],
                amount=amount,
                date=now(),
                principal=principal,
                interest=interest,
                method="Demo bank account",
                dueDate=b["due"],
                postedAt=now(),
                balanceAfter=a["outstanding"],
                status="Successful",
            ),
        )
        notice(
            actor,
            "Payment received",
            "Your payment receipt is ready.",
            "EMI & payments",
        )
        extra["reference"], message = target, "Demo payment completed."
    elif action == "autopay":
        allow("Customer")
        require(w.demo, "Live auto-debit requires a bank mandate.")
        a = find("applications", target)
        a["autopay"] = not a["autopay"]
        message = "Auto-debit preference updated."
    elif action == "upload":
        allow("Customer", "Sales Officer")
        a = find("applications", b.get("app"))
        if role == "Sales Officer":
            require(
                sales_application_access(w, actor, me, a, d["profiles"]),
                "You may upload documents only for your assigned applications.",
                403,
            )
        try:
            raw = base64.b64decode(b.get("content", ""), validate=True)
        except (ValueError, TypeError):
            raise DomainError("Invalid file data.")
        require(0 < len(raw) <= 3 * 1024 * 1024, "Choose a file smaller than 3 MB.")
        mime = (
            "application/pdf"
            if raw.startswith(b"%PDF-")
            else "image/png"
            if raw.startswith(bytes.fromhex("89504e470d0a1a0a"))
            else "image/jpeg"
            if raw.startswith(bytes.fromhex("ffd8ff"))
            else ""
        )
        require(
            mime and b.get("category") in DOC_TYPES,
            "Select a valid document type and PDF, PNG, or JPG file.",
        )
        old = next(
            (
                x
                for x in d["documents"]
                if x["id"] == b.get("replace")
                and x["owner"] == a["owner"]
                and x["app"] == a["id"]
            ),
            {},
        )
        target = old.get("id") or ref("DOC")
        name = re.sub(r"[^\w.() -]", "_", string(b.get("name"), 140))
        PrivateDocument.objects.update_or_create(
            workspace=w,
            reference=target,
            defaults=dict(owner=a["owner"], filename=name, content_type=mime, content=raw),
        )
        doc = dict(
            id=target,
            owner=a["owner"],
            app=a["id"],
            name=name,
            mime=mime,
            size=len(raw),
            category=b["category"],
            status="Pending review",
            date=now(),
            note="Awaiting officer verification",
            history=[
                *old.get("history", []),
                dict(
                    action="Uploaded",
                    date=now(),
                    actor=me["name"],
                    note="Document submitted for review.",
                ),
            ],
        )
        d["documents"] = [doc] + [x for x in d["documents"] if x["id"] != target]
        message = "Document uploaded securely."
    elif action == "verify_document":
        allow("Sales Officer", "Loan Officer", "Credit Manager", "Administrator")
        doc = find("documents", target)
        application = find("applications", doc["app"])
        if role == "Sales Officer":
            require(
                sales_application_access(
                    w, actor, me, application, d["profiles"]
                ),
                "You may verify documents only for applications assigned to you or in your branch.",
                403,
            )
            require(
                b.get("status") in ["Sales verified", "Re-upload required"] and len(note) >= 2,
                "Provide a Sales verification outcome and remarks.",
            )
            if b["status"] == "Sales verified":
                application["stage"] = "Document verification"
                history(
                    application,
                    "Documents sales-verified",
                    "Documents passed initial Sales Officer review and were routed to the Loan Officer.",
                    True,
                )
                for loan_officer in d["profiles"]:
                    if loan_officer.get("role") == "Loan Officer" and loan_officer.get("active", True):
                        notice(
                            loan_officer["id"],
                            "Documents ready for Loan Officer verification",
                            application["id"] + " · Sales Officer document review completed.",
                            "Applications",
                        )
        else:
            require(
                b.get("status") in ["Verified", "Re-upload required"] and len(note) >= 2,
                "Provide a verification outcome and remarks.",
            )
        doc.update(status=b["status"], note=note)
        doc["history"].append(
            dict(date=now(), action=b["status"], actor=me["name"], note=note)
        )
        notice(
            doc["owner"],
            "Document review complete",
            doc["name"] + ": " + doc["status"],
            "Documents",
        )
        message = "Verification recorded."
    elif action == "ticket":
        require(
            len(string(b.get("subject"))) >= 3
            and len(string(b.get("description"))) >= 5,
            "Include a subject and description.",
        )
        target = ref("SUP")
        d["tickets"].insert(
            0,
            dict(
                id=target,
                owner=actor,
                subject=string(b["subject"], 120),
                category=string(b.get("category"), 60),
                status="Open",
                date=now(),
                messages=[
                    dict(
                        text=string(b["description"], 3000),
                        author=me["name"],
                        date=now(),
                    )
                ],
            ),
        )
        notice(
            "staff", "New support request", string(b["subject"], 120), "Support center"
        )
        message = f"Support request {target} created."
    elif action == "reply":
        t = find("tickets", target)
        if role == "Branch Manager":
            require(
                t["owner"] == actor
                or any(
                    p["id"] == t["owner"] and p["branch"] == me["branch"]
                    for p in d["profiles"]
                ),
                "Request not found.",
                404,
            )
        require(
            role != "Finance Manager" or t["owner"] == actor, "Request not found.", 404
        )
        require(string(b.get("text")), "Enter your message.")
        t["messages"].append(
            dict(text=string(b["text"], 3000), author=me["name"], date=now())
        )
        t["status"] = "Resolved" if b.get("resolve") is True else "In progress"
        notice(
            "staff" if role == "Customer" else t["owner"],
            "Support request updated",
            t["subject"],
            "Support center",
        )
        message = "Reply sent."
    elif action == "read_notices":
        for n in d["notices"]:
            if finance.visible_notice(n["owner"], me):
                n["read"] = True
        message = "Notifications marked as read."
    elif action == "policy":
        allow("Administrator")
        p = d["policy"]
        p.update(
            minScore=number(b.get("minScore"), 300, 900, "Credit score"),
            minIncome=number(b.get("minIncome"), 0, 10000000, "Minimum income"),
            maxDti=number(b.get("maxDti"), 1, 90, "DTI"),
            maxLtv=number(b.get("maxLtv"), 1, 100, "LTV"),
            version=p["version"] + 1,
            branch=string(b.get("branch"), 80) or p["branch"],
        )
        message = "Credit policy published."
    elif action == "product":
        allow("Administrator")
        old = next((p for p in d["products"] if p["id"] == target), {})
        target = old.get("id") or ref("PR")
        category = "POTLA Auto Loan"
        p = dict(
            id=target,
            name=string(b.get("name"), 100),
            description=string(b.get("description"), 300),
            category=category,
            rate=number(b.get("rate"), 0.1, 48, "Rate"),
            fee=number(b.get("fee"), 0, 12, "Fee"),
            min=number(b.get("min"), 1000, 100000000, "Minimum"),
            max=number(b.get("max"), 1000, 1000000000, "Maximum"),
            minTerm=number(b.get("minTerm"), 1, 360, "Minimum term"),
            maxTerm=number(b.get("maxTerm"), 1, 360, "Maximum term"),
            active=b.get("active") is True,
            version=old.get("version", 0) + 1,
        )
        require(
            len(p["name"]) >= 3
            and p["max"] >= p["min"]
            and p["maxTerm"] >= p["minTerm"],
            "Check product limits and name.",
        )
        d["products"] = [p] + [x for x in d["products"] if x["id"] != target]
        message = "Product configuration published."
    elif action == "user":
        allow("Administrator")
        require(
            b.get("role")
            in list(access.CAPS) + [r["name"] for r in d.get("roleDefinitions", [])]
            and target != actor,
            "Invalid role or self-modification.",
        )
        require(len(string(b.get("name"))) >= 2, "Enter a full name.")
        p = next((x for x in d["profiles"] if x["id"] == target), None)
        if (
            me["role"] == "System Administrator"
            or "roles.manage" not in access.definition(d, me["role"])[1]
        ):
            protected = {"Administrator", "Super Administrator", "System Administrator"}
            require(
                access.definition(d, b["role"])[0] not in protected
                and (not p or access.definition(d, p["role"])[0] not in protected),
                "Only a super administrator can manage administrative privileges.",
                403,
            )
        if not p:
            email = string(b.get("email"), 254).lower()
            require(
                re.match(r"^[^\s@]+@[^\s@]+\.[^\s@]+$", email), "Enter a valid email."
            )
            require(
                not any(x["email"] == email for x in d["profiles"]),
                "Email already registered.",
            )
            p = profile(ref("USR"), string(b["name"], 80), email, b["role"])
            d["profiles"].append(p)
            if not w.demo:
                from .authentication import create_credentials

                create_credentials(w, p, string(b.get("password"), 200))
        p.update(
            name=string(b["name"], 80),
            role=b["role"],
            active=b.get("active") is True,
            branch=string(b.get("branch"), 80),
            department=string(b.get("department"), 80),
        )
        target = p["id"]
        message = "User permissions saved."
    else:
        raise DomainError("Unknown operation.")
    a = dict(
        id=ref("AUD"),
        actor=me["name"],
        role=role,
        action=action.replace("_", " "),
        target=target,
        date=now(),
        detail=note or message,
    )
    d["audit"].insert(0, a)
    AuditEvent.objects.create(
        workspace=w,
        actor=me["id"],
        action=action,
        target=target,
        before_hash=before,
        after_hash=digest(d),
    )
    w.save(update_fields=["data"])
    return dict(data=scope(w, actor), message=message, **extra)

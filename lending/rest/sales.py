"""Sales Officer lead management, follow-ups, targets, and reports."""

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from .. import access, authentication, domain
from ..domain import profile, ref
from ..models import (
    AutoDealer,
    PanIdentity,
    SalesInteraction,
    SalesLead,
    SalesTarget,
    Workspace,
)
from .reports import report_file


VEHICLE_TYPES = dict(SalesLead.VEHICLE_CHOICES)
LEAD_STATUSES = dict(SalesLead.STATUS_CHOICES)


def current(request, permission="sales.manage"):
    workspace_id, actor = request.lending_identity
    workspace = Workspace.objects.get(pk=workspace_id)
    access.authorize(workspace.data, actor, permission)
    return workspace, actor


def amount(value, label, default="0"):
    try:
        result = Decimal(str(default if value in (None, "") else value))
    except (InvalidOperation, ValueError, TypeError):
        raise domain.DomainError(f"Enter a valid {label}.")
    domain.require(
        result.is_finite()
        and Decimal("0") <= result <= Decimal("999999999999.99"),
        f"Enter a valid {label}.",
    )
    return result


def date_time(value, label="follow-up date"):
    if not value:
        return None
    try:
        result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        raise domain.DomainError(f"Enter a valid {label}.")
    if timezone.is_naive(result):
        result = timezone.make_aware(result, timezone.get_current_timezone())
    return result


def audit(w, actor, action, target, detail):
    profile_record = next(
        (person for person in w.data.get("profiles", []) if person["id"] == actor),
        None,
    )
    domain.require(profile_record, "Sales Officer profile not found.", 403)
    from .workspace import log

    log(
        w,
        profile_record,
        action,
        str(target),
        detail,
        domain.digest(w.data),
    )


def lead_json(lead, include_interactions=False):
    row = {
        "id": lead.id,
        "name": lead.name,
        "date_of_birth": lead.date_of_birth.isoformat() if lead.date_of_birth else None,
        "mobile": lead.mobile,
        "email": lead.email,
        "pan_number": f"******{lead.pan_last4}" if lead.pan_last4 else "",
        "aadhaar_last4": lead.aadhaar_last4,
        "address": lead.address,
        "employment_type": lead.employment_type,
        "employer": lead.employer,
        "monthly_income": str(lead.monthly_income),
        "employment_duration_months": lead.employment_duration_months,
        "existing_obligations": str(lead.existing_obligations),
        "vehicle_type": lead.vehicle_type,
        "manufacturer": lead.manufacturer,
        "vehicle_model": lead.vehicle_model,
        "variant": lead.variant,
        "vehicle_condition": lead.vehicle_condition,
        "vehicle_registration": lead.vehicle_registration,
        "on_road_price": str(lead.on_road_price),
        "dealer_id": lead.dealer_id,
        "dealer_name": lead.dealer.name if lead.dealer_id else lead.dealer_name,
        "requested_amount": str(lead.requested_amount),
        "down_payment": str(lead.down_payment),
        "requested_tenure_months": lead.requested_tenure_months,
        "follow_up_at": lead.follow_up_at.isoformat() if lead.follow_up_at else None,
        "status": lead.status,
        "status_label": LEAD_STATUSES[lead.status],
        "interest_level": lead.interest_level,
        "notes": lead.notes,
        "application_reference": lead.application_reference,
        "created_at": lead.created_at.isoformat(),
        "updated_at": lead.updated_at.isoformat(),
    }
    if include_interactions:
        row["interactions"] = [
            {
                "id": item.id,
                "channel": item.channel,
                "summary": item.summary,
                "follow_up_at": item.follow_up_at.isoformat() if item.follow_up_at else None,
                "created_at": item.created_at.isoformat(),
            }
            for item in lead.interactions.all()
        ]
    return row


class SalesDashboard(APIView):
    def get(self, request):
        w, actor = current(request)
        leads = SalesLead.objects.filter(workspace=w, sales_officer=actor)
        applications = list(w.data.get("applications", []))
        today = timezone.localdate()
        month = today.replace(day=1)
        week_start = today.fromordinal(today.toordinal() - today.weekday())
        targets = SalesTarget.objects.filter(
            workspace=w, sales_officer=actor, month=month
        ).first()
        statuses = [app.get("stage", "") for app in applications]
        submitted = sum(stage not in ("Draft", "") for stage in statuses)
        approved = sum(stage in ("Approved", "Sanctioned", "Accepted", "Disbursed", "Repaid") for stage in statuses)
        disbursed = [app for app in applications if app.get("stage") == "Disbursed"]
        today_followups = leads.filter(follow_up_at__date=today).count()
        scheduled = SalesInteraction.objects.filter(
            lead__workspace=w,
            lead__sales_officer=actor,
            channel="meeting",
            follow_up_at__date=today,
        ).count()
        total_leads = leads.count()
        converted = leads.filter(status__in=("application_created", "converted")).count()
        today_leads = leads.filter(created_at__date=today).count()
        week_leads = leads.filter(created_at__date__gte=week_start).count()
        month_leads = leads.filter(created_at__date__gte=month).count()
        return Response({
            "metrics": {
                "total_leads": total_leads,
                "new_enquiries": leads.filter(status="new").count(),
                "qualified_leads": leads.filter(status__in=("interested", "follow_up", "documents_pending")).count(),
                "applications_created": converted,
                "applications_submitted": submitted,
                "applications_pending": sum(stage in ("Submitted", "Document verification", "KYC verification", "Credit assessment", "Eligibility assessment", "Awaiting decision") for stage in statuses),
                "applications_approved": approved,
                "applications_rejected": sum(stage == "Rejected" for stage in statuses),
                "applications_disbursed": len(disbursed),
                "followups_today": today_followups,
                "meetings_today": scheduled,
                "monthly_lead_target": targets.monthly_target if targets else 0,
                "achieved_leads": month_leads,
                "daily_target_achievement": round(today_leads * 100 / targets.daily_target, 1) if targets and targets.daily_target else 0,
                "weekly_target_achievement": round(week_leads * 100 / targets.weekly_target, 1) if targets and targets.weekly_target else 0,
                "monthly_target_achievement": round(month_leads * 100 / targets.monthly_target, 1) if targets and targets.monthly_target else 0,
                "loan_amount_generated": str(sum((Decimal(str(app.get("amount", 0))) for app in applications), Decimal("0"))),
                "approved_loan_amount": str(sum((Decimal(str(app.get("amount", 0))) for app in applications if app.get("stage") in ("Approved", "Sanctioned", "Accepted", "Disbursed", "Repaid")), Decimal("0"))),
                "disbursed_loan_amount": str(sum((Decimal(str(app.get("amount", 0))) for app in disbursed), Decimal("0"))),
                "conversion_ratio": round(converted * 100 / total_leads, 1) if total_leads else 0,
                "daily_target": targets.daily_target if targets else 0,
                "weekly_target": targets.weekly_target if targets else 0,
                "monthly_amount_target": str(targets.monthly_amount_target) if targets else "0",
            },
            "leads": [lead_json(lead) for lead in leads[:8]],
            "applications": [
                {
                    "reference": app["id"],
                    "customer": next((p["name"] for p in w.data.get("profiles", []) if p["id"] == app.get("owner")), "Customer"),
                    "stage": app.get("stage", ""),
                    "amount": app.get("amount", 0),
                    "updated": app.get("updated", ""),
                }
                for app in applications[:10]
            ],
            "dealer_performance": [
                {
                    "dealer": dealer.name,
                    "leads": leads.filter(dealer=dealer).count(),
                    "applications": leads.filter(dealer=dealer, application_reference__gt="").count(),
                    "disbursed": sum(
                        app.get("stage") == "Disbursed"
                        for lead in leads.filter(dealer=dealer, application_reference__gt="")
                        for app in applications
                        if app.get("id") == lead.application_reference
                    ),
                }
                for dealer in AutoDealer.objects.filter(
                    workspace=w, saleslead__sales_officer=actor
                ).distinct()
            ],
            "products": [
                {"id": p["id"], "name": p["name"]}
                for p in w.data.get("products", [])
                if p.get("active") and p.get("category") == "POTLA Auto Loan"
            ],
        })


class SalesLeads(APIView):
    def get(self, request, lead_id=None):
        w, actor = current(request)
        qs = SalesLead.objects.filter(workspace=w, sales_officer=actor).select_related("dealer").prefetch_related("interactions")
        if lead_id is not None:
            lead = qs.filter(pk=lead_id).first()
            domain.require(lead, "Lead not found.", 404)
            return Response(lead_json(lead, True))
        status = request.query_params.get("status")
        if status:
            domain.require(status in LEAD_STATUSES, "Choose a valid lead status.")
            qs = qs.filter(status=status)
        search = request.query_params.get("search", "").strip()
        if search:
            from django.db.models import Q
            qs = qs.filter(Q(name__icontains=search) | Q(mobile__icontains=search) | Q(email__icontains=search))
        return Response({"count": qs.count(), "results": [lead_json(lead) for lead in qs]})

    @transaction.atomic
    def post(self, request, lead_id=None):
        w, actor = current(request)
        b = request.data
        if lead_id is not None:
            lead = SalesLead.objects.select_for_update().filter(
                workspace=w, sales_officer=actor, pk=lead_id
            ).first()
            domain.require(lead, "Lead not found.", 404)
            domain.require(not lead.application_reference, "Converted leads cannot be edited.")
            if "status" in b:
                status = str(b.get("status", ""))
                domain.require(status in LEAD_STATUSES, "Choose a valid lead status.")
                domain.require(status not in ("converted", "application_created"), "Use application conversion to update this status.")
                lead.status = status
            if "follow_up_at" in b:
                lead.follow_up_at = date_time(b.get("follow_up_at"))
            if "notes" in b:
                lead.notes = domain.string(b.get("notes"), 3000)
            lead.save()
            audit(w, actor, "Sales lead updated", lead.id, lead.status)
            return Response(lead_json(lead))

        name = domain.string(b.get("name"), 120)
        mobile = re.sub(r"[\s()+-]", "", str(b.get("mobile", "")))
        vehicle_type = str(b.get("vehicle_type", ""))
        domain.require(len(name) >= 2, "Enter the customer's full name.")
        domain.require(re.fullmatch(r"\d{10,15}", mobile), "Enter a valid mobile number.")
        email = domain.string(b.get("email"), 254).lower()
        domain.require(
            not email or re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email),
            "Enter a valid email address.",
        )
        domain.require(vehicle_type in VEHICLE_TYPES, "Choose a valid vehicle type.")
        dob_value = str(b.get("date_of_birth", "")).strip()
        try:
            birth_date = date.fromisoformat(dob_value) if dob_value else None
        except ValueError:
            raise domain.DomainError("Enter a valid date of birth.")
        if birth_date:
            age = date.today().year - birth_date.year - (
                (date.today().month, date.today().day) < (birth_date.month, birth_date.day)
            )
            domain.require(age >= 18, "The applicant must be at least 18 years old.")
        pan = re.sub(r"\s+", "", domain.string(b.get("pan_number"), 24)).upper()
        domain.require(
            not pan or re.fullmatch(r"[A-Z]{5}\d{4}[A-Z]", pan),
            "Enter a valid PAN number.",
        )
        aadhaar_last4 = domain.string(b.get("aadhaar_last4"), 4)
        domain.require(
            not aadhaar_last4 or re.fullmatch(r"\d{4}", aadhaar_last4),
            "Enter only the last four digits of Aadhaar.",
        )
        employment_type = str(b.get("employment_type", ""))
        domain.require(not employment_type or employment_type in ("Salaried", "Self-employed"), "Choose a valid employment type.")
        dealer = None
        if b.get("dealer_id"):
            dealer = AutoDealer.objects.filter(workspace=w, pk=b["dealer_id"]).first()
            domain.require(dealer, "Dealer not found.", 404)
        lead = SalesLead.objects.create(
            workspace=w,
            sales_officer=actor,
            name=name,
            date_of_birth=birth_date,
            mobile=mobile,
            email=email,
            pan_lookup=authentication.pan_digest(pan) if pan else "",
            pan_last4=pan[-4:] if pan else "",
            aadhaar_last4=aadhaar_last4,
            address=domain.string(b.get("address"), 500),
            employment_type=employment_type,
            employer=domain.string(b.get("employer"), 120),
            monthly_income=amount(b.get("monthly_income"), "monthly income"),
            employment_duration_months=int(amount(b.get("employment_duration_months"), "employment duration")),
            existing_obligations=amount(b.get("existing_obligations"), "existing obligations"),
            vehicle_type=vehicle_type,
            manufacturer=domain.string(b.get("manufacturer"), 100),
            vehicle_model=domain.string(b.get("vehicle_model"), 100),
            variant=domain.string(b.get("variant"), 100),
            vehicle_condition=str(b.get("vehicle_condition", "new")),
            vehicle_registration=domain.string(b.get("vehicle_registration"), 32),
            on_road_price=amount(b.get("on_road_price"), "on-road price"),
            dealer=dealer,
            dealer_name=domain.string(b.get("dealer_name"), 160),
            requested_amount=amount(b.get("requested_amount"), "requested loan amount"),
            down_payment=amount(b.get("down_payment"), "down payment"),
            requested_tenure_months=int(amount(b.get("requested_tenure_months", 60), "loan tenure")),
            follow_up_at=date_time(b.get("follow_up_at")),
            status=str(b.get("status", "new")),
            interest_level=domain.string(b.get("interest_level"), 20),
            notes=domain.string(b.get("notes"), 3000),
        )
        domain.require(lead.status in LEAD_STATUSES, "Choose a valid lead status.")
        domain.require(lead.vehicle_condition in ("new", "used"), "Choose new or used vehicle condition.")
        domain.require(lead.requested_tenure_months in range(1, 361), "Loan tenure must be between 1 and 360 months.")
        domain.require(lead.employment_duration_months <= 600, "Employment duration is too large.")
        audit(w, actor, "Sales lead created", lead.id, lead.status)
        return Response(lead_json(lead), status=201)

    def patch(self, request, lead_id=None):
        return self.post(request, lead_id)


class SalesInteractions(APIView):
    @transaction.atomic
    def post(self, request, lead_id):
        w, actor = current(request)
        lead = SalesLead.objects.select_for_update().filter(
            workspace=w, sales_officer=actor, pk=lead_id
        ).first()
        domain.require(lead, "Lead not found.", 404)
        channel = str(request.data.get("channel", ""))
        summary = domain.string(request.data.get("summary"), 2000)
        domain.require(channel in ("call", "email", "meeting", "note"), "Choose a valid interaction type.")
        domain.require(len(summary) >= 3, "Enter discussion notes.")
        follow_up = date_time(request.data.get("follow_up_at"))
        item = SalesInteraction.objects.create(
            lead=lead, actor=actor, channel=channel, summary=summary, follow_up_at=follow_up
        )
        if follow_up:
            lead.follow_up_at = follow_up
        if lead.status == "new":
            lead.status = "contacted"
        lead.save(update_fields=["follow_up_at", "status", "updated_at"])
        audit(w, actor, "Customer interaction recorded", lead.id, channel + ": " + summary)
        return Response({
            "id": item.id,
            "lead": lead.id,
            "channel": item.channel,
            "summary": item.summary,
            "follow_up_at": item.follow_up_at.isoformat() if item.follow_up_at else None,
        }, status=201)


class SalesConversion(APIView):
    @transaction.atomic
    def post(self, request, lead_id):
        w, actor = current(request)
        lead = SalesLead.objects.select_for_update().filter(
            workspace=w, sales_officer=actor, pk=lead_id
        ).first()
        domain.require(lead, "Lead not found.", 404)
        domain.require(not lead.application_reference, "This lead already has an application.", 409)
        domain.require(
            lead.status != "not_interested",
            "Reopen this lead before creating an application.",
            409,
        )
        vehicle_value = amount(
            request.data.get("on_road_price", lead.on_road_price),
            "vehicle on-road price",
        )
        domain.require(
            vehicle_value > 0,
            "Enter the vehicle on-road price before submitting the application.",
        )
        product_id = str(request.data.get("product", ""))
        product = next(
            (p for p in w.data.get("products", []) if p["id"] == product_id and p.get("active") and p.get("category") == "POTLA Auto Loan"),
            None,
        )
        domain.require(product, "Select an active auto-loan product.")
        customer = next(
            (
                p for p in w.data.get("profiles", [])
                if p.get("role") == "Customer"
                and (
                    (lead.email and p.get("email", "").lower() == lead.email.lower())
                    or p.get("mobile", "") == lead.mobile
                )
            ),
            None,
        )
        if not customer:
            customer = profile(
                ref("CUS"),
                lead.name,
                lead.email or f"{lead.mobile}@lead.potla.invalid",
            )
            w.data["profiles"].append(customer)
        if lead.pan_lookup and not w.demo:
            identity, _ = PanIdentity.objects.get_or_create(
                pan_digest=lead.pan_lookup,
                defaults={"sales_lead": lead},
            )
            domain.require(
                identity.sales_lead_id == lead.pk
                or (
                    identity.membership_id
                    and identity.membership.actor == customer["id"]
                ),
                "This PAN is already associated with another customer or application. Contact Customer Support.",
                409,
            )
        customer.update(
            mobile=lead.mobile,
            address=lead.address,
            income=int(lead.monthly_income),
            obligations=int(lead.existing_obligations),
            employment=lead.employment_type,
            employer=lead.employer,
            active=True,
            kyc=customer.get("kyc", "Not verified"),
            verified=customer.get("verified", False),
        )
        lead.customer_profile = customer["id"]
        lead.on_road_price = vehicle_value
        lead.save(update_fields=["customer_profile", "on_road_price", "updated_at"])
        w.save(update_fields=["data"])
        result = domain.operate(
            request,
            "apply",
            {
                "salesLeadId": lead.id,
                "product": product_id,
                "amount": request.data.get("amount", lead.requested_amount),
                "tenure": request.data.get("tenure", lead.requested_tenure_months),
                "employment": lead.employment_type or "Salaried",
                "employer": lead.employer or "Not provided",
                "income": lead.monthly_income,
                "obligations": lead.existing_obligations,
                "downPayment": lead.down_payment,
                "purpose": request.data.get("purpose", f"{VEHICLE_TYPES[lead.vehicle_type]}: {lead.manufacturer} {lead.vehicle_model} {lead.variant}".strip()),
                "consent": True,
            },
        )
        return Response({
            "reference": result["reference"],
            "status": "Submitted",
            "message": "Application submitted to the Loan Officer workflow.",
        }, status=201)


class SalesTargets(APIView):
    def get(self, request):
        w, actor = current(request)
        month = timezone.localdate().replace(day=1)
        target = SalesTarget.objects.filter(workspace=w, sales_officer=actor, month=month).first()
        return Response({
            "month": month.isoformat(),
            "daily_target": target.daily_target if target else 0,
            "weekly_target": target.weekly_target if target else 0,
            "monthly_target": target.monthly_target if target else 0,
            "monthly_amount_target": str(target.monthly_amount_target) if target else "0",
        })

    @transaction.atomic
    def post(self, request):
        w, actor = current(request)
        today = timezone.localdate()
        target, _ = SalesTarget.objects.select_for_update().get_or_create(
            workspace=w, sales_officer=actor, month=today.replace(day=1)
        )
        for key in ("daily_target", "weekly_target", "monthly_target"):
            value = int(amount(request.data.get(key, getattr(target, key)), key))
            domain.require(value <= 1000000, f"{key.replace('_', ' ').capitalize()} is too large.")
            setattr(target, key, value)
        target.monthly_amount_target = amount(
            request.data.get("monthly_amount_target", target.monthly_amount_target),
            "monthly amount target",
        )
        target.save()
        audit(w, actor, "Sales targets updated", target.id, "Monthly target " + str(target.monthly_target))
        return Response({"message": "Sales targets saved."})


class SalesDealers(APIView):
    def get(self, request):
        w, _actor = current(request, "dealers.read")
        dealers = AutoDealer.objects.filter(workspace=w).order_by("name")
        return Response({
            "count": dealers.count(),
            "results": [
                {"id": d.id, "code": d.code, "name": d.name, "status": d.status, "address": d.address, "contact_name": d.contact_name, "contact_email": d.contact_email, "contact_phone": d.contact_phone, "branch": d.branch}
                for d in dealers
            ],
        })

    @transaction.atomic
    def post(self, request):
        w, _actor = current(request, "dealers.manage")
        name = domain.string(request.data.get("name"), 160)
        domain.require(len(name) >= 2, "Enter the dealer or showroom name.")
        dealer = AutoDealer.objects.create(
            workspace=w,
            code="SAL-" + ref("DLR")[-12:],
            name=name,
            address=domain.string(request.data.get("address"), 500),
            contact_name=domain.string(request.data.get("contact_name"), 120),
            contact_email=domain.string(request.data.get("contact_email"), 254),
            contact_phone=domain.string(request.data.get("contact_phone"), 24),
            branch=domain.string(request.data.get("branch"), 80),
        )
        audit(w, _actor, "Dealer referral registered", dealer.id, dealer.name)
        return Response({"id": dealer.id, "name": dealer.name, "status": dealer.status}, status=201)


class SalesReports(APIView):
    def get(self, request, report_type):
        w, actor = current(request, "reports.read")
        leads = SalesLead.objects.filter(workspace=w, sales_officer=actor).select_related("dealer")
        today = timezone.localdate()
        columns = ["Lead", "Customer", "Mobile", "Vehicle", "Dealer", "Status", "Follow-up", "Application"]
        rows = [
            [lead.id, lead.name, lead.mobile, VEHICLE_TYPES[lead.vehicle_type], lead.dealer.name if lead.dealer_id else lead.dealer_name, LEAD_STATUSES[lead.status], lead.follow_up_at.isoformat() if lead.follow_up_at else "", lead.application_reference]
            for lead in leads
        ]
        if report_type == "daily-leads":
            rows = [
                row for row, lead in zip(rows, leads)
                if timezone.localtime(lead.created_at).date() == today
            ]
        elif report_type == "followups":
            rows = [row for row, lead in zip(rows, leads) if lead.follow_up_at]
        elif report_type == "pending-documents":
            documents = [
                item for item in w.data.get("documents", [])
                if item.get("app") in {
                    lead.application_reference for lead in leads
                    if lead.application_reference
                }
                and item.get("status") in ("Pending review", "Re-upload required", "Rejected")
            ]
            columns = ["Application", "Document", "Category", "Status", "Updated"]
            rows = [
                [item.get("app"), item.get("name"), item.get("category"), item.get("status"), item.get("date", "")]
                for item in documents
            ]
        elif report_type in ("applications", "monthly-applications"):
            columns = ["Reference", "Customer", "Product", "Amount", "Stage", "Updated"]
            rows = [
                [app.get("id"), lead.name, app.get("product", ""), app.get("amount", 0), app.get("stage", ""), app.get("updated", "")]
                for lead in leads if lead.application_reference
                for app in w.data.get("applications", [])
                if app.get("id") == lead.application_reference and app.get("salesOfficer") == actor
            ]
            if report_type == "monthly-applications":
                rows = [
                    row for row in rows
                    if str(row[-1])[:10] >= today.replace(day=1).isoformat()
                ]
        elif report_type == "dealers":
            columns = ["Dealer", "Leads", "Applications", "Disbursed"]
            rows = []
            dealer_names = sorted({
                lead.dealer.name if lead.dealer_id else lead.dealer_name
                for lead in leads
                if lead.dealer_id or lead.dealer_name
            })
            app_by_reference = {
                app["id"]: app for app in w.data.get("applications", [])
                if app.get("salesOfficer") == actor
            }
            for dealer_name in dealer_names:
                dealer_leads = [
                    lead for lead in leads
                    if (lead.dealer.name if lead.dealer_id else lead.dealer_name) == dealer_name
                ]
                dealer_apps = [
                    app_by_reference[lead.application_reference]
                    for lead in dealer_leads
                    if lead.application_reference in app_by_reference
                ]
                rows.append([
                    dealer_name,
                    len(dealer_leads),
                    len(dealer_apps),
                    sum(app.get("stage") == "Disbursed" for app in dealer_apps),
                ])
        elif report_type == "performance":
            month_leads = leads.filter(created_at__date__gte=today.replace(day=1)).count()
            month_target = SalesTarget.objects.filter(
                workspace=w, sales_officer=actor, month=today.replace(day=1)
            ).first()
            columns = ["Period", "Leads", "Target", "Achievement %", "Converted", "Conversion %"]
            target_value = month_target.monthly_target if month_target else 0
            converted = leads.filter(status__in=("converted", "application_created")).count()
            rows = [[
                today.strftime("%B %Y"),
                month_leads,
                target_value,
                round(month_leads * 100 / target_value, 1) if target_value else 0,
                converted,
                round(converted * 100 / leads.count(), 1) if leads.exists() else 0,
            ]]
        elif report_type not in ("leads",):
            raise domain.DomainError("Unknown sales report.", 404)
        fmt = request.query_params.get("format_file", "xlsx")
        return report_file(
            "Sales Officer " + report_type.capitalize(),
            columns,
            rows,
            "Generated " + date.today().isoformat(),
            fmt,
            "Potla-sales-" + report_type,
        )


class SalesPrescreen(APIView):
    @transaction.atomic
    def post(self, request, lead_id):
        w, actor = current(request)
        lead = SalesLead.objects.filter(
            workspace=w, sales_officer=actor, pk=lead_id
        ).first()
        domain.require(lead, "Lead not found.", 404)
        products = {
            p["id"]: p
            for p in w.data.get("products", [])
            if p.get("active") and p.get("category") == "POTLA Auto Loan"
        }
        product = products.get(str(request.data.get("product", "")))
        domain.require(product, "Select an active auto-loan product.")
        income = lead.monthly_income
        obligations = lead.existing_obligations
        amount_value = amount(
            request.data.get("amount", lead.requested_amount), "requested loan amount"
        )
        tenure = int(amount(request.data.get("tenure", lead.requested_tenure_months), "loan tenure"))
        domain.require(tenure in range(1, 361), "Loan tenure must be between 1 and 360 months.")
        domain.require(
            product["min"] <= amount_value <= product["max"],
            "Requested amount is outside product limits.",
        )
        domain.require(
            product["minTerm"] <= tenure <= product["maxTerm"],
            "Requested tenure is outside product limits.",
        )
        annual_rate = Decimal(str(product["rate"]))
        monthly_rate = annual_rate / Decimal("1200")
        factor = (Decimal("1") + monthly_rate) ** tenure
        estimated_emi = (
            amount_value * monthly_rate * factor / (factor - Decimal("1"))
            if monthly_rate
            else amount_value / tenure
        )
        dti = obligations / max(income, Decimal("1")) * Decimal("100")
        foir = (obligations + estimated_emi) / max(income, Decimal("1")) * Decimal("100")
        vehicle_value = amount(
            request.data.get("on_road_price", lead.on_road_price),
            "vehicle on-road price",
        )
        domain.require(
            vehicle_value > 0,
            "Enter the vehicle on-road price to calculate loan-to-value.",
        )
        ltv = amount_value / vehicle_value * Decimal("100")
        policy = w.data.get("policy", {})
        max_dti = Decimal(str(policy.get("maxDti", 55)))
        max_ltv = Decimal(str(policy.get("maxLtv", 90)))
        min_income = Decimal(str(policy.get("minIncome", 0)))
        status = (
            "Requires Credit Team Review"
            if income <= 0 or not lead.employment_type or lead.employment_type == "Self-employed"
            else "Not Eligible"
            if income < min_income or foir > max_dti or ltv > max_ltv
            else "Conditionally Eligible"
            if foir > max_dti * Decimal("0.8") or ltv > max_ltv * Decimal("0.9")
            else "Eligible"
        )
        audit(w, actor, "Lead preliminary eligibility screened", lead.id, status)
        return Response({
            "assessment": status,
            "preliminary_only": True,
            "estimated_emi": str(estimated_emi.quantize(Decimal("0.01"))),
            "foir_percent": str(foir.quantize(Decimal("0.01"))),
            "dti_percent": str(dti.quantize(Decimal("0.01"))),
            "ltv_percent": str(ltv.quantize(Decimal("0.01"))),
            "credit_score": None,
            "message": "This estimate is not a credit decision. Final eligibility is determined by the authorized credit team.",
        })

from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.exceptions import PermissionDenied

from .. import access, domain
from ..models import (
    Workspace,
    AutoLoanProduct,
    AutoDealer,
    AutoVehicle,
    AutoLoanApplication,
    AutoEligibilityResult,
    AutoLoanAccount,
    AutoEMISchedule,
    AutoPayment,
)


def decimal_value(value, default="0"):
    try:
        return Decimal(str(value if value is not None else default))
    except Exception:
        return Decimal(default)


def workspace(request):
    wid, _actor = request.lending_identity
    return Workspace.objects.get(pk=wid)


class AutoResource(APIView):
    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        workspace_id, actor = request.lending_identity
        w = Workspace.objects.get(pk=workspace_id)
        person = next(
            (profile for profile in w.data.get("profiles", []) if profile["id"] == actor),
            None,
        )
        if person and person["role"] == "Sales Officer":
            raise PermissionDenied(
                "Sales Officers must use the assigned-lead workflow for auto-loan records."
            )

    def identity(self, request):
        wid, actor = request.lending_identity
        return Workspace.objects.get(pk=wid), actor


class AutoProducts(AutoResource):
    def get(self, request):
        w = workspace(request)
        qs = AutoLoanProduct.objects.filter(workspace=w).order_by("name")
        return Response({"count": qs.count(), "results": [
            {
                "id": p.id, "code": p.code, "name": p.name,
                "product_type": p.product_type, "active": p.active,
                "minimum_amount": str(p.minimum_amount),
                "maximum_amount": str(p.maximum_amount),
                "interest_rate": str(p.interest_rate),
                "interest_type": p.interest_type,
                "minimum_tenure_months": p.minimum_tenure_months,
                "maximum_tenure_months": p.maximum_tenure_months,
                "processing_fee_percent": str(p.processing_fee_percent),
                "down_payment_percent": str(p.down_payment_percent),
                "maximum_ltv_percent": str(p.maximum_ltv_percent),
                "minimum_credit_score": p.minimum_credit_score,
            } for p in qs
        ]})

    @transaction.atomic
    def post(self, request):
        w = workspace(request)
        b = request.data
        minimum = decimal_value(b.get("minimum_amount"))
        maximum = decimal_value(b.get("maximum_amount"))
        if maximum < minimum:
            return Response({"error": "Maximum amount must not be below minimum amount."}, status=400)
        p = AutoLoanProduct.objects.create(
            workspace=w,
            code=str(b.get("code", "")).strip(),
            name=str(b.get("name", "")).strip(),
            product_type=str(b.get("product_type", "new_car")).strip(),
            description=str(b.get("description", "")).strip(),
            minimum_amount=minimum,
            maximum_amount=maximum,
            interest_rate=decimal_value(b.get("interest_rate")),
            interest_type=str(b.get("interest_type", "fixed")),
            minimum_tenure_months=int(b.get("minimum_tenure_months", 12)),
            maximum_tenure_months=int(b.get("maximum_tenure_months", 84)),
            processing_fee_percent=decimal_value(b.get("processing_fee_percent")),
            down_payment_percent=decimal_value(b.get("down_payment_percent")),
            maximum_ltv_percent=decimal_value(b.get("maximum_ltv_percent", 90)),
            minimum_credit_score=int(b.get("minimum_credit_score", 650)),
            maximum_vehicle_age_years=int(b.get("maximum_vehicle_age_years", 30)),
            eligibility_criteria=b.get("eligibility_criteria", {}),
            part_payment_rules=b.get("part_payment_rules", {}),
            required_documents=b.get("required_documents", []),
            approval_hierarchy=b.get("approval_hierarchy", []),
            foreclosure_charges=b.get("foreclosure_charges", {}),
        )
        return Response({"id": p.id, "name": p.name}, status=201)


class AutoCustomers(AutoResource):
    def get(self, request):
        w = workspace(request)
        return Response({"results": w.data.get("profiles", [])})

    def post(self, request):
        w = workspace(request)
        b = request.data
        profile = {
            "id": str(b.get("id") or "customer-" + __import__("secrets").token_hex(6)),
            "name": str(b.get("name", "")).strip(),
            "email": str(b.get("email", "")).strip(),
            "mobile": str(b.get("mobile", "")).strip(),
            "address": str(b.get("address", "")).strip(),
            "employment": str(b.get("employment", "")).strip(),
            "income": int(decimal_value(b.get("income"), "0")),
            "obligations": int(decimal_value(b.get("existing_liabilities"), "0")),
            "creditScore": int(b.get("credit_score", 0)),
            "role": "Customer",
            "active": True,
            "branch": str(b.get("branch", "")).strip(),
            "kyc": "Not verified",
            "verified": False,
        }
        w.data.setdefault("profiles", []).append(profile)
        w.save(update_fields=["data"])
        return Response(profile, status=201)


class AutoVehicles(AutoResource):
    def get(self, request):
        w = workspace(request)
        qs = AutoVehicle.objects.filter(workspace=w).order_by("-created_at")
        return Response({"count": qs.count(), "results": [
            {"id": v.id, "category": v.category, "manufacturer": v.manufacturer,
             "model": v.model, "variant": v.variant, "registration_number": v.registration_number,
             "vin": v.vin, "rc_verified": v.rc_verified,
             "on_road_price": str(v.on_road_price), "valuation_amount": str(v.valuation_amount) if v.valuation_amount is not None else None}
            for v in qs
        ]})

    @transaction.atomic
    def post(self, request):
        w = workspace(request)
        b = request.data
        dealer = None
        if b.get("dealer"):
            dealer = AutoDealer.objects.filter(workspace=w, pk=b["dealer"]).first()
        v = AutoVehicle.objects.create(
            workspace=w, owner=str(b.get("owner", "")),
            category=str(b.get("category", "new_car")),
            manufacturer=str(b.get("manufacturer", "")).strip(),
            model=str(b.get("model", "")).strip(),
            variant=str(b.get("variant", "")).strip(),
            manufacturing_year=int(b.get("manufacturing_year", date.today().year)),
            condition=str(b.get("condition", "new")),
            fuel_type=str(b.get("fuel_type", "petrol")),
            transmission=str(b.get("transmission", "")).strip(),
            ex_showroom_price=decimal_value(b.get("ex_showroom_price")),
            on_road_price=decimal_value(b.get("on_road_price")),
            insurance_amount=decimal_value(b.get("insurance_amount")),
            registration_charges=decimal_value(b.get("registration_charges")),
            accessories_amount=decimal_value(b.get("accessories_amount")),
            invoice_value=decimal_value(b.get("invoice_value")),
            vin=str(b.get("vin", "")).strip(),
            engine_number=str(b.get("engine_number", "")).strip(),
            registration_number=str(b.get("registration_number", "")).strip(),
            rc_verified=bool(b.get("rc_verified", False)),
            hypothecation_status=str(b.get("hypothecation_status", "")).strip(),
            previous_owners=int(b["previous_owners"]) if b.get("previous_owners") is not None else None,
            kilometres_driven=int(b["kilometres_driven"]) if b.get("kilometres_driven") is not None else None,
            valuation_amount=decimal_value(b["valuation_amount"]) if b.get("valuation_amount") is not None else None,
            dealer=dealer,
        )
        return Response({"id": v.id, "registration_number": v.registration_number}, status=201)


class AutoApplications(AutoResource):
    def get(self, request, identifier=None):
        w = workspace(request)
        qs = AutoLoanApplication.objects.filter(workspace=w).select_related("product","vehicle").order_by("-created_at")
        if identifier:
            item = qs.filter(application_number=identifier).first()
            if not item:
                return Response({"error": "Application not found."}, status=404)
            return Response({"id": item.id, "application_number": item.application_number, "status": item.status})
        return Response({"count": qs.count(), "results": [
            {"id": a.id, "application_number": a.application_number, "product": a.product.name,
             "vehicle": a.vehicle.model, "status": a.status, "requested_amount": str(a.requested_amount)}
            for a in qs
        ]})

    @transaction.atomic
    def post(self, request):
        w = workspace(request)
        b = request.data
        product = AutoLoanProduct.objects.filter(workspace=w, pk=b.get("product")).first()
        vehicle = AutoVehicle.objects.filter(workspace=w, pk=b.get("vehicle")).first()
        if not product or not vehicle:
            return Response({"error": "Valid product and vehicle are required."}, status=400)
        amount = decimal_value(b.get("requested_amount"))
        if amount < product.minimum_amount or amount > product.maximum_amount:
            return Response({"error": "Requested amount is outside product limits."}, status=400)
        tenure = int(b.get("requested_tenure_months", product.minimum_tenure_months))
        if not product.minimum_tenure_months <= tenure <= product.maximum_tenure_months:
            return Response({"error": "Requested tenure is outside product limits."}, status=400)
        app = AutoLoanApplication.objects.create(
            workspace=w, product=product, vehicle=vehicle,
            owner=str(b.get("owner", "")), branch=str(b.get("branch", "")),
            employment_type=str(b.get("employment_type", "")),
            monthly_net_income=decimal_value(b.get("monthly_net_income")),
            business_income=decimal_value(b.get("business_income")),
            existing_monthly_obligations=decimal_value(b.get("existing_monthly_obligations")),
            requested_amount=amount, requested_tenure_months=tenure,
            down_payment=decimal_value(b.get("down_payment")),
            credit_score=int(b["credit_score"]) if b.get("credit_score") is not None else None,
            purpose=str(b.get("purpose", "")),
        )
        return Response({"id": app.id, "application_number": app.application_number, "status": app.status}, status=201)


class AutoApplicationAction(AutoResource):
    @transaction.atomic
    def post(self, request, identifier, operation):
        w, actor = self.identity(request)
        app = AutoLoanApplication.objects.select_for_update().filter(
            workspace=w, application_number=identifier
        ).first()
        if not app:
            return Response({"error": "Application not found."}, status=404)
        me = access.authorize(w.data, actor, "applications.decide" if operation in ("approve", "reject") else "applications.accept" if operation == "accept" else "applications.create")
        if operation in ("submit", "accept"):
            domain.require(app.owner == actor, "This application does not belong to you.", 403)
        if operation == "submit":
            domain.require(app.status in ("draft", "submitted"), "This application cannot be submitted now.", 409)
            app.status = "submitted"
        elif operation in ("approve", "reject"):
            domain.require(app.status in ("awaiting_approval", "credit_assessment"), "Application is not awaiting a credit decision.", 409)
            from ..models import AutoApproval, AutoSanction
            remarks = str(request.data.get("remarks", "")).strip()
            domain.require(len(remarks) >= 4, "A credit decision rationale is required.")
            if operation == "approve":
                amount = decimal_value(request.data.get("approved_amount"))
                rate = decimal_value(request.data.get("interest_rate"))
                tenure = int(request.data.get("tenure_months") or 0)
                domain.require(0 < amount <= app.requested_amount, "Approved amount must be positive and no higher than requested.")
                domain.require(0 < rate <= 48 and 1 <= tenure <= 360, "Enter a valid approved rate and tenure.")
                AutoSanction.objects.update_or_create(
                    application=app,
                    defaults={"approved_amount": amount, "interest_rate": rate, "tenure_months": tenure, "terms": str(request.data.get("terms", remarks))[:4000], "issued_by": actor, "expires_at": date.today() + timedelta(days=30), "accepted_at": None},
                )
                AutoApproval.objects.update_or_create(
                    application=app, level=1,
                    defaults={"actor": actor, "role": me["role"], "decision": "approved", "remarks": remarks},
                )
                app.status = "sanctioned"
            else:
                AutoApproval.objects.update_or_create(
                    application=app, level=1,
                    defaults={"actor": actor, "role": me["role"], "decision": "rejected", "remarks": remarks},
                )
                app.status = "rejected"
        elif operation == "accept":
            sanction = getattr(app, "sanction", None)
            domain.require(sanction and app.status == "sanctioned", "A current approved sanction is required.", 409)
            domain.require(sanction.expires_at >= date.today(), "This sanction has expired.", 409)
            sanction.accepted_at = timezone.now()
            sanction.save(update_fields=["accepted_at"])
            app.status = "accepted"
        else:
            return Response({"error": "Unknown application operation."}, status=404)
        app.save(update_fields=["status", "updated_at"])
        if operation == "approve":
            from ..customer_notifications import queue_customer_email

            queue_customer_email(
                workspace=w,
                recipient_actor=app.owner,
                event_key=f"auto-application-approved-{app.pk}",
                event_type="application_approved",
                subject="POTLA FINANCE SOLUTIONS – Loan Application Approved",
                template_name="application_approved",
                context={
                    "application_reference": app.application_number,
                    "approved_amount": str(amount),
                    "interest_rate": str(rate),
                    "tenure_months": tenure,
                    "event_date": timezone.localtime().strftime(
                        "%d %B %Y, %I:%M %p"
                    ),
                },
            )
        return Response({"application_number": app.application_number, "status": app.status})


class AutoEligibility(AutoResource):
    @transaction.atomic
    def post(self, request):
        w = workspace(request)
        app = AutoLoanApplication.objects.select_for_update().filter(workspace=w, application_number=request.data.get("application_number")).first()
        if not app:
            return Response({"error": "Application not found."}, status=404)
        income = app.monthly_net_income
        obligations = app.existing_monthly_obligations
        annual_rate = app.product.interest_rate
        r = annual_rate / Decimal("1200")
        n = app.requested_tenure_months
        factor = (Decimal("1") + r) ** n
        proposed = app.requested_amount * r * factor / (factor - Decimal("1")) if r else app.requested_amount / n
        proposed = proposed.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        foir = (obligations + proposed) / max(income, Decimal("1")) * Decimal("100")
        vehicle_value = app.vehicle.valuation_amount or app.vehicle.on_road_price
        ltv = app.requested_amount / max(vehicle_value, Decimal("1")) * Decimal("100")
        affordable = max(Decimal("0"), income * Decimal("55") / Decimal("100") - obligations)
        maximum = min(app.product.maximum_amount, vehicle_value * app.product.maximum_ltv_percent / Decimal("100"))
        score = app.credit_score or 0
        eligible = foir <= Decimal("55") and ltv <= app.product.maximum_ltv_percent and score >= app.product.minimum_credit_score
        risk = "low" if eligible and score >= 750 else "medium" if eligible else "high"
        result, _ = AutoEligibilityResult.objects.update_or_create(
            application=app,
            defaults={
                "monthly_net_income": income, "existing_monthly_obligations": obligations,
                "proposed_emi": proposed, "foir_percent": foir.quantize(Decimal("0.001")),
                "eligible_vehicle_value": vehicle_value, "ltv_percent": ltv.quantize(Decimal("0.001")),
                "down_payment": app.down_payment, "maximum_eligible_amount": maximum,
                "maximum_affordable_emi": affordable, "risk_grade": risk,
                "credit_score": app.credit_score, "eligible": eligible,
                "assessed_by": request.lending_identity[1],
            },
        )
        return Response({
            "eligible": result.eligible, "foir_percent": str(result.foir_percent),
            "ltv_percent": str(result.ltv_percent), "maximum_eligible_amount": str(result.maximum_eligible_amount),
            "maximum_affordable_emi": str(result.maximum_affordable_emi), "proposed_emi": str(result.proposed_emi),
            "risk_grade": result.risk_grade,
        })


class AutoAccounts(AutoResource):
    def get(self, request, account_id=None):
        w = workspace(request)
        qs = AutoLoanAccount.objects.filter(workspace=w).select_related("application")
        if account_id:
            item = qs.filter(account_number=account_id).first()
            if not item:
                return Response({"error": "Loan account not found."}, status=404)
            return Response({
                "account_number": item.account_number, "principal": str(item.principal),
                "outstanding_principal": str(item.outstanding_principal),
                "interest_rate": str(item.interest_rate), "tenure_months": item.tenure_months,
                "status": item.status,
            })
        return Response({"count": qs.count(), "results": [
            {"account_number": a.account_number, "outstanding_principal": str(a.outstanding_principal), "status": a.status}
            for a in qs
        ]})

    def schedule(self, request, account_id):
        w = workspace(request)
        account = AutoLoanAccount.objects.filter(workspace=w, account_number=account_id).first()
        if not account:
            return Response({"error": "Loan account not found."}, status=404)
        return Response({"results": [
            {"installment_number": s.installment_number, "due_date": str(s.due_date),
             "emi_amount": str(s.emi_amount), "principal_component": str(s.principal_component),
             "interest_component": str(s.interest_component), "closing_balance": str(s.closing_balance),
             "status": s.status}
            for s in account.schedule.all()
        ]})


class AutoDealers(AutoResource):
    def get(self, request):
        w = workspace(request)
        qs = AutoDealer.objects.filter(workspace=w).order_by("name")
        return Response({"count": qs.count(), "results": [
            {"id": d.id, "code": d.code, "name": d.name, "status": d.status,
             "contact_phone": d.contact_phone, "commission_percent": str(d.commission_percent)}
            for d in qs
        ]})

    @transaction.atomic
    def post(self, request):
        w = workspace(request)
        b = request.data
        dealer = AutoDealer.objects.create(
            workspace=w,
            code=str(b.get("code", "")).strip(),
            name=str(b.get("name", "")).strip(),
            status=str(b.get("status", "pending")),
            address=str(b.get("address", "")).strip(),
            contact_name=str(b.get("contact_name", "")).strip(),
            contact_email=str(b.get("contact_email", "")).strip(),
            contact_phone=str(b.get("contact_phone", "")).strip(),
            bank_account_last4=str(b.get("bank_account_last4", "")).strip(),
            commission_percent=decimal_value(b.get("commission_percent")),
            branch=str(b.get("branch", "")).strip(),
        )
        return Response({"id": dealer.id, "code": dealer.code, "name": dealer.name}, status=201)


class AutoAccountSchedule(AutoResource):
    def get(self, request, account_id):
        w = workspace(request)
        account = AutoLoanAccount.objects.filter(workspace=w, account_number=account_id).first()
        if not account:
            return Response({"error": "Loan account not found."}, status=404)
        return Response({"account_number": account.account_number, "results": [
            {"installment_number": s.installment_number, "due_date": str(s.due_date),
             "opening_balance": str(s.opening_balance), "emi_amount": str(s.emi_amount),
             "principal_component": str(s.principal_component), "interest_component": str(s.interest_component),
             "closing_balance": str(s.closing_balance), "paid_amount": str(s.paid_amount), "status": s.status}
            for s in account.schedule.all()
        ]})


class AutoDisbursements(AutoResource):
    def post(self, request):
        return Response(
            {"error": "Direct disbursement posting is disabled. Use Finance verification, Branch Manager approval, and a configured payment provider."},
            status=410,
        )


class AutoAccountAction(AutoResource):
    @transaction.atomic
    def post(self, request, account_id, operation):
        w = workspace(request)
        account = AutoLoanAccount.objects.select_for_update().filter(
            workspace=w, account_number=account_id
        ).first()
        if not account:
            return Response({"error": "Loan account not found."}, status=404)
        if operation == "part-payment":
            amount = decimal_value(request.data.get("amount"))
            if amount <= 0:
                return Response({"error": "Part-payment amount must be positive."}, status=400)
            account.outstanding_principal = max(Decimal("0"), account.outstanding_principal - amount)
        elif operation == "foreclosure":
            account.status = "closed"
        elif operation == "closure":
            if account.outstanding_principal != Decimal("0"):
                return Response({"error": "Final balance must be zero before closure."}, status=400)
            account.status = "closed"
        else:
            return Response({"error": "Unknown account operation."}, status=404)
        account.save(update_fields=["status","outstanding_principal"])
        return Response({"account_number": account.account_number, "status": account.status,
                         "outstanding_principal": str(account.outstanding_principal)})


class AutoPayments(AutoResource):
    @transaction.atomic
    def post(self, request):
        w = workspace(request)
        b = request.data
        key = str(b.get("idempotency_key", "")).strip()
        if not key:
            return Response({"error": "idempotency_key is required."}, status=400)
        account = AutoLoanAccount.objects.select_for_update().filter(workspace=w, account_number=b.get("account_number")).first()
        if not account:
            return Response({"error": "Loan account not found."}, status=404)
        existing = AutoPayment.objects.filter(workspace=w, idempotency_key=key).first()
        if existing:
            return Response({"id": existing.id, "status": existing.status, "duplicate": True})
        amount = decimal_value(b.get("amount"))
        payment = AutoPayment.objects.create(
            workspace=w, account=account, idempotency_key=key,
            bank_reference=str(b.get("bank_reference", "")).strip(),
            amount=amount,
            method=str(b.get("method", "bank_transfer")),
        )
        return Response({"id": payment.id, "status": payment.status, "duplicate": False}, status=201)


class AutoReports(AutoResource):
    def get(self, request, kind):
        w = workspace(request)
        applications = AutoLoanApplication.objects.filter(workspace=w)
        accounts = AutoLoanAccount.objects.filter(workspace=w)
        if kind == "dashboard":
            return Response({
                "application_count": applications.count(),
                "account_count": accounts.count(),
                "active_accounts": accounts.exclude(status="closed").count(),
                "outstanding_principal": str(sum((a.outstanding_principal for a in accounts.exclude(status="closed")), Decimal("0"))),
            })
        if kind == "collections":
            return Response({"results": list(accounts.filter(status="overdue").values("account_number","outstanding_principal"))})
        if kind == "overdue":
            return Response({"count": accounts.filter(status="overdue").count(), "results": []})
        return Response({"error": "Unknown report kind."}, status=404)

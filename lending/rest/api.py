"""REST resources for origination, servicing, finance and administration."""

import base64
import uuid
import hashlib
import secrets
from datetime import date, timedelta
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from rest_framework.authentication import SessionAuthentication
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from ..models import Workspace, Membership, ApiGrant, AccessEvent, EmployeeInvitation
from .. import domain, authentication, views, payments, access
from .serializers import (
    clean,
    LoginInput,
    RegistrationInput,
    ResetInput,
    OtpInput,
    LoanInput,
    TicketInput,
    UploadInput,
)
from .workspace import enrich_demo, snapshot, governance, effective, log, ACTORS
from .tokens import start, rotate, retire_cookie, audit
from .branch_directory import BranchDirectory


class PublicAuth(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_scope = "login"

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        SessionAuthentication().enforce_csrf(request)


class Auth(PublicAuth):
    def post(self, request, operation):
        if operation == "refresh":
            return rotate(Response({}), request)
        if operation == "employee-register":
            b = clean(RegistrationInput, request.data)
            b = {k: str(v) if isinstance(v, uuid.UUID) else v for k, v in b.items()}
            try:
                r = authentication.authentication(request._request, "register", b)
            except domain.DomainError:
                raise
            if r.get("error"):
                return Response(r, status=400)
            if r.get("data"):
                m = Membership.objects.select_related("workspace", "user").get(user=request._request.user)
                request._request.session.flush()
                r["data"] = snapshot(m.workspace, m.actor)
                retire_cookie(request)
                return start(Response(r, status=201), m, request)
            return Response(r)
        if operation == "demo":
            domain.require(settings.DEMO_ENABLED, "Demo workspaces are disabled.", 403)
            retire_cookie(request)
            with transaction.atomic():
                w = Workspace.objects.create(demo=True, data=enrich_demo())
                from .lenders import seed_lender_catalog
                seed_lender_catalog(w)
                u = get_user_model().objects.create_user(
                    username="demo-" + uuid.uuid4().hex, password=None
                )
                m = Membership.objects.create(
                    user=u,
                    workspace=w,
                    actor=ACTORS["Administrator"],
                    recovery_hash="!",
                )
                return start(Response({"data": snapshot(w, m.actor)}), m, request)
        raw = request._request
        # Use the existing password/MFA checks; the resulting Django login is exchanged, not retained.
        if operation in ("login", "register", "reset", "otp", "verify"):
            cls = {
                "login": LoginInput,
                "register": RegistrationInput,
                "reset": ResetInput,
                "verify": OtpInput,
            }.get(operation)
            b = (
                clean(cls, request.data)
                if cls
                else {"email": str(request.data.get("email", ""))[:254]}
            )
            if operation == "register":
                b["role"] = "customer"
            b = {k: str(v) if isinstance(v, uuid.UUID) else v for k, v in b.items()}
            action = {"otp": "request_otp", "verify": "verify_otp"}.get(
                operation, operation
            )
            try:
                r = authentication.authentication(raw, action, b)
            except domain.DomainError:
                if action == "login":
                    audit(
                        request,
                        "Sign-in failed",
                        Membership.objects.filter(
                            user__username=b.get("email", "").lower()
                        ).first(),
                    )
                raise
            if r.get("error"):
                return Response(r, status=400)
            if r.get("data"):
                m = Membership.objects.select_related("workspace", "user").get(
                    user=raw.user
                )
                raw.session.flush()
                r["data"] = snapshot(m.workspace, m.actor)
                retire_cookie(request)
                return start(
                    Response(r, status=201 if operation == "register" else 200),
                    m,
                    request,
                )
            return Response(r)
        raise domain.DomainError("Unknown authentication operation.", 404)


class EmployeeInvite(APIView):
    @transaction.atomic
    def post(self, request):
        wid, actor = request.lending_identity
        w = Workspace.objects.select_for_update().get(pk=wid)
        me = access.authorize(w.data, actor, "users.manage")
        role = str(request.data.get("role", "")).strip()
        email = str(request.data.get("email", "")).strip().lower()
        require_role = {
            "loan_officer",
            "credit_manager",
            "finance_manager",
            "administrator",
            "super_administrator",
            "system_administrator",
            "branch_manager",
            "customer_support_executive",
            "sales_officer",
            "collection_manager",
        }
        if role not in require_role:
            return Response({"error": "Choose an authorized employee role."}, status=400)
        if not email or "@" not in email:
            return Response({"error": "Enter a valid official email."}, status=400)
        token = secrets.token_urlsafe(32)
        invitation = EmployeeInvitation.objects.create(
            workspace=w,
            email=email,
            role=role,
            institution_code=str(request.data.get("institution_code", "POTLA-DEMO-001")).strip().upper(),
            token_hash=hashlib.sha256(token.encode()).hexdigest(),
            invited_by=me["name"],
            expires_at=timezone.now() + timedelta(days=2),
        )
        return Response({
            "invitation_id": invitation.id,
            "email": invitation.email,
            "role": invitation.role,
            "expires_at": invitation.expires_at.isoformat(),
            "invitation_token": token,
        }, status=201)


class Logout(APIView):
    def post(self, request):
        g = request.lending_grant
        g.revoked = True
        g.save(update_fields=["revoked"])
        retire_cookie(request)
        audit(request, "Signed out", request.lending_member, g)
        r = Response({"message": "You are signed out."})
        r.delete_cookie(settings.REFRESH_COOKIE, path="/api/v1/auth/", samesite="Lax")
        return r


class Resource(APIView):
    throttle_scope = "api"

    def state(self, r):
        wid, actor = r.lending_identity
        with transaction.atomic():
            w = Workspace.objects.select_for_update().get(pk=wid)
            effective(w)
            return snapshot(w, actor)

    def act(self, r, action, b, application_reference=None):
        wid, actor = r.lending_identity
        with transaction.atomic():
            w = Workspace.objects.select_for_update().get(pk=wid)
            effective(w)
            output = domain.operate(
                r, action, b, application_reference=application_reference
            )
            w.refresh_from_db()
            output["data"] = snapshot(w, actor)
            return output

    def list(self, r, items, search=""):
        q = r.query_params.get("search", "").lower().strip()
        matches = [
            x
            for x in items
            if not q or q in " ".join(str(x.get(k, "")) for k in search.split()).lower()
        ]
        f = r.query_params.get("status")
        matches = [x for x in matches if not f or x.get("stage", x.get("status")) == f]
        order = r.query_params.get("ordering", "-date")
        key = order.lstrip("-")
        if key in ["date", "amount", "name", "stage", "updated", "createdAt"]:
            matches.sort(
                key=lambda x: x.get(key, 0) if key == "amount" else str(x.get(key, "")),
                reverse=order.startswith("-"),
            )
        try:
            size = max(1, min(100, int(r.query_params.get("page_size", 20))))
            page = max(1, int(r.query_params.get("page", 1)))
        except ValueError:
            raise domain.DomainError("Page and page size must be integers.")
        return Response(
            {
                "count": len(matches),
                "page": page,
                "page_size": size,
                "results": matches[(page - 1) * size : page * size],
            }
        )


class WorkspaceView(Resource):
    def get(self, r):
        d = self.state(r)
        return Response({"data": d})


class PortalAccess(Resource):
    def get(self, r, portal_role=None):
        wid, actor = r.lending_identity
        w = Workspace.objects.get(pk=wid)
        role = next(
            (p["role"] for p in w.data.get("profiles", []) if p["id"] == actor),
            "",
        )
        role_code = authentication.normalize_role(role)
        if portal_role and not authentication.role_matches_portal(role, portal_role):
            return Response({"error": "Access denied for this portal."}, status=403)
        return Response({
            "role": role,
            "role_code": role_code,
            "active": True,
        })


class DemoRole(Resource):
    @transaction.atomic
    def post(self, r):
        m = (
            Membership.objects.select_for_update()
            .select_related("workspace", "user")
            .get(pk=r.lending_member.pk)
        )
        domain.require(
            settings.DEMO_ENABLED and m.workspace.demo,
            "Live accounts cannot switch roles.",
            403,
        )
        role = domain.string(r.data.get("role"), 80)
        branch = domain.string(r.data.get("branch"), 80)
        d = m.workspace.data
        access.ensure(d, True)
        m.workspace.save(update_fields=["data"])
        p = next(
            (
                profile
                for profile in d["profiles"]
                if profile["role"] == role
                and profile["active"]
                and (
                    role != "Branch Manager"
                    or not branch
                    or str(profile.get("branch", "")).strip() == branch
                )
            ),
            None,
        )
        domain.require(p, "Workspace unavailable.")
        m.actor = p["id"]
        m.session_version += 1
        m.save(update_fields=["actor", "session_version"])
        ApiGrant.objects.filter(membership=m, revoked=False).update(revoked=True)
        retire_cookie(r)
        return start(
            Response(
                {
                    "data": snapshot(m.workspace, m.actor),
                    "message": "Switched to " + role + " workspace.",
                }
            ),
            m,
            r,
        )


class Applications(Resource):
    def get(self, r, identifier=None):
        data = self.state(r)["applications"]
        return (
            Response(next((a for a in data if a["id"] == identifier), {}))
            if identifier and any(a["id"] == identifier for a in data)
            else (
                Response({"error": "Application not found."}, status=404)
                if identifier
                else self.list(r, data, "id product category stage officer")
            )
        )

    def post(self, r, identifier=None):
        domain.require(
            not identifier, "Create an application using the collection endpoint.", 405
        )
        workspace_id, actor = r.lending_identity
        workspace = Workspace.objects.get(pk=workspace_id)
        profile = next(
            (
                person
                for person in workspace.data.get("profiles", [])
                if person.get("id") == actor
            ),
            None,
        )
        domain.require(
            not profile
            or profile.get("role") != "Customer"
            or workspace.demo,
            "Customer applications must complete email OTP verification before submission.",
            403,
        )
        return Response(self.act(r, "apply", clean(LoanInput, r.data)), status=201)


class ApplicationAction(Resource):
    def post(self, r, identifier, operation):
        if operation == "request-document":
            with transaction.atomic():
                wid, actor = r.lending_identity
                w = Workspace.objects.select_for_update().get(pk=wid)
                me = access.authorize(w.data, actor, "applications.notes")
                a = next(
                    (a for a in w.data["applications"] if a["id"] == identifier), None
                )
                domain.require(a, "Application not found.", 404)
                if me["role"] == "Sales Officer":
                    domain.require(
                        a.get("salesOfficer") == actor,
                        "Application not found.",
                        404,
                    )
                category = domain.string(r.data.get("category"), 60)
                message = domain.string(r.data.get("note"), 1000)
                domain.require(
                    category in domain.DOC_TYPES and len(message) >= 5,
                    "Choose a document and enter a request.",
                )
                before = domain.digest(w.data)
                a["history"].append(
                    dict(
                        date=domain.now(),
                        actor=me["name"],
                        action="Document requested",
                        note=category + ": " + message,
                    )
                )
                w.data["notices"].insert(
                    0,
                    dict(
                        id=domain.ref("NT"),
                        owner=a["owner"],
                        date=domain.now(),
                        title="Additional document required",
                        text=a["id"] + " · " + category + ": " + message,
                        read=False,
                        page="Documents",
                    ),
                )
                if a.get("salesOfficer"):
                    w.data["notices"].insert(
                        0,
                        dict(
                            id=domain.ref("NT"),
                            owner=a["salesOfficer"],
                            date=domain.now(),
                            title="Application clarification requested",
                            text=a["id"] + " · " + category + ": " + message,
                            read=False,
                            page="Applications",
                        ),
                    )
                log(w, me, "Document requested", identifier, message, before)
                return Response(
                    {
                        "data": snapshot(w, actor),
                        "message": "Document request delivered to the customer.",
                    }
                )
        actions = {
            "advance": "process",
            "decision": "decision",
            "sanction": "sanction",
            "accept": "accept",
            "disburse": "disburse",
            "assign": "assign",
            "notes": "note",
            "resubmit": "resubmit",
        }
        domain.require(operation in actions, "Unknown workflow transition.", 404)
        if operation == "sanction":
            domain.require(
                len(str(r.data.get("terms", "")).strip()) >= 10,
                "Provide the sanction terms.",
            )
        with transaction.atomic():
            result = self.act(r, actions[operation], {**r.data, "id": identifier})
            if operation == "disburse":
                workspace = Workspace.objects.get(pk=r.lending_identity[0])
                if not workspace.demo:
                    application = next(
                        (
                            item
                            for item in workspace.data.get("applications", [])
                            if item.get("id") == identifier
                        ),
                        None,
                    )
                    disbursement = next(
                        (
                            item
                            for item in workspace.data.get("finance", {}).get(
                                "disbursements", []
                            )
                            if item.get("loan") == identifier
                        ),
                        None,
                    )
                    if application and disbursement:
                        from ..customer_notifications import queue_customer_email

                        queue_customer_email(
                            workspace=workspace,
                            recipient_actor=application.get("owner"),
                            event_key=f"legacy-loan-disbursed-{identifier}",
                            event_type="loan_disbursed",
                            subject="POTLA FINANCE SOLUTIONS – Loan Disbursement Confirmed",
                            template_name="loan_disbursed",
                            context={
                                "application_reference": identifier,
                                "loan_account_number": identifier,
                                "disbursed_amount": str(disbursement.get("amount", "")),
                                "bank_reference": disbursement.get("reference", ""),
                                "event_date": timezone.localtime().strftime(
                                    "%d %B %Y, %I:%M %p"
                                ),
                            },
                        )
            if (
                operation == "decision"
                and r.data.get("decision") == "Approved"
            ):
                workspace = Workspace.objects.get(pk=r.lending_identity[0])
                application = next(
                    (
                        item
                        for item in workspace.data.get("applications", [])
                        if item.get("id") == identifier
                    ),
                    None,
                )
                if application:
                    from ..customer_notifications import queue_customer_email

                    queue_customer_email(
                        workspace=workspace,
                        recipient_actor=application.get("owner"),
                        event_key=f"legacy-application-approved-{identifier}",
                        event_type="application_approved",
                        subject="POTLA FINANCE SOLUTIONS – Loan Application Approved",
                        template_name="application_approved",
                        context={
                            "application_reference": identifier,
                            "approved_amount": application.get(
                                "recommended", application.get("amount", "")
                            ),
                            "interest_rate": application.get("rate", ""),
                            "tenure_months": application.get("tenure", ""),
                            "event_date": timezone.localtime().strftime(
                                "%d %B %Y, %I:%M %p"
                            ),
                        },
                    )
            if operation == "sanction":
                w = Workspace.objects.select_for_update().get(pk=r.lending_identity[0])
                a = next(x for x in w.data["applications"] if x["id"] == identifier)
                before = domain.digest(w.data)
                a["sanctionTerms"] = domain.string(r.data["terms"], 4000)
                a["sanctionExpires"] = (date.today() + timedelta(days=30)).isoformat()
                log(
                    w,
                    result["data"]["me"],
                    "Sanction terms recorded",
                    identifier,
                    "Terms and 30-day acceptance deadline recorded.",
                    before,
                )
                result["data"] = snapshot(w, r.lending_identity[1])
            return Response(result)


class Products(Resource):
    def get(self, r):
        return self.list(r, self.state(r)["products"], "id name category")

    def post(self, r):
        domain.require(
            not r.data.get("id"),
            "Existing products must be updated through their resource.",
            400,
        )
        return Response(self.act(r, "product", dict(r.data)), status=201)

    def patch(self, r, identifier):
        d = self.state(r)
        old = next((x for x in d["products"] if x["id"] == identifier), None)
        domain.require(old, "Product not found.", 404)
        domain.require(
            float(r.data.get("rate", old["rate"])) == old["rate"]
            and float(r.data.get("fee", old["fee"])) == old["fee"],
            "Submit pricing changes for independent approval.",
        )
        return Response(self.act(r, "product", {**old, **r.data, "id": identifier}))


class Documents(Resource):
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get(self, r):
        return self.list(r, self.state(r)["documents"], "id name app category status")

    def post(self, r):
        b = clean(UploadInput, r.data)
        f = b.pop("file")
        b.update(name=f.name, content=base64.b64encode(f.read()).decode())
        return Response(self.act(r, "upload", b), status=201)


class DocumentFile(Resource):
    def get(self, r, identifier):
        domain.require(
            any(d["id"] == identifier for d in self.state(r)["documents"]),
            "Document not found.",
            404,
        )
        return views.document(r._request, identifier)


class DocumentReview(Resource):
    def post(self, r, identifier):
        wid, _actor = r.lending_identity
        with transaction.atomic():
            workspace = Workspace.objects.select_for_update().get(pk=wid)
            document = next(
                (
                    item
                    for item in workspace.data.get("documents", [])
                    if item.get("id") == identifier
                ),
                None,
            )
            domain.require(document, "Document not found.", 404)
            was_verified = document.get("status") == "Verified"
            result = self.act(r, "verify_document", {**r.data, "id": identifier})
            if r.data.get("status") == "Verified" and not was_verified:
                from ..customer_notifications import queue_customer_email

                queue_customer_email(
                    workspace=workspace,
                    recipient_actor=document.get("owner"),
                    event_key=f"document-verified-{identifier}",
                    event_type="document_verified",
                    subject="POTLA FINANCE SOLUTIONS – Loan Document Verified",
                    template_name="document_verified",
                    context={
                        "application_reference": document.get("app", ""),
                        "document_name": document.get("name", "Loan document"),
                        "event_date": timezone.localtime().strftime(
                            "%d %B %Y, %I:%M %p"
                        ),
                    },
                )
            return Response(result)


class Tickets(Resource):
    def get(self, r):
        return self.list(r, self.state(r)["tickets"], "id subject status category")

    def post(self, r, identifier=None):
        return Response(
            self.act(
                r,
                "reply" if identifier else "ticket",
                {**r.data, "id": identifier}
                if identifier
                else clean(TicketInput, r.data),
            ),
            status=200 if identifier else 201,
        )


class Me(Resource):
    def get(self, r):
        return Response(self.state(r)["me"])

    def patch(self, r):
        return Response(self.act(r, "profile", {**self.state(r)["me"], **r.data}))


class Payments(Resource):
    def get(self, r):
        return self.list(r, self.state(r)["payments"], "id app product method")

    def post(self, r):
        return Response(self.act(r, "pay", dict(r.data)), status=201)


class Checkout(Resource):
    def post(self, r):
        return payments.checkout(r._request)


class FinanceCommand(Resource):
    def post(self, r, operation):
        keys = {
            "receive": "record_collection",
            "remind": "collection_reminder",
            "follow-up": "collection_followup",
            "complete": "close_followup",
            "reminders": "run_aging_alerts",
            "import": "bank_import",
            "review": "bank_review",
        }
        domain.require(operation in keys, "Unknown finance action.", 404)
        return Response(self.act(r, keys[operation], dict(r.data)))


class Governance(Resource):
    def get(self, r):
        return self.list(r, self.state(r).get("governance", []), "id label kind state")

    def post(self, r, identifier=None):
        return Response(
            governance(
                *r.lending_identity,
                r.data.get("operation", "propose") if identifier else "propose",
                r.data,
                identifier,
            )
        )


class Users(Resource):
    def get(self, r):
        d = self.state(r)
        domain.require(
            "customers.read" in d["capabilities"]
            or "users.manage" in d["capabilities"],
            "Directory access required.",
            403,
        )
        return self.list(r, d["profiles"], "id name email role branch")

    def post(self, r):
        return Response(self.act(r, "user", dict(r.data)), status=201)

    def patch(self, r, identifier):
        return Response(self.act(r, "user", {**r.data, "id": identifier}))


class Notifications(Resource):
    def get(self, r):
        return self.list(r, self.state(r)["notices"], "id title text")

    def post(self, r):
        return Response(self.act(r, "read_notices", {}))


class Audit(Resource):
    def get(self, r):
        d = self.state(r)
        domain.require(
            "audit.read" in d["capabilities"] and d["role"] == "Administrator",
            "Administrator access required.",
            403,
        )
        events = [
            dict(
                id="ACCESS-" + str(e.pk),
                actor=e.actor,
                action=e.event,
                date=e.created_at.isoformat(),
                target=e.session_reference,
                detail="IP: " + str(e.ip_address or "not recorded"),
                role="Authentication",
            )
            for e in AccessEvent.objects.filter(
                workspace_id=r.lending_identity[0]
            ).order_by("-created_at")[:300]
        ]
        return self.list(r, d["audit"] + events, "actor action target detail")


class Branches(Resource):
    def get(self, r):
        return BranchDirectory().get(r)

    @transaction.atomic
    def post(self, r):
        wid, actor = r.lending_identity
        w = Workspace.objects.select_for_update().get(pk=wid)
        me = access.authorize(w.data, actor, "branches.manage")
        name = domain.string(r.data.get("name"), 80)
        code = domain.string(r.data.get("code"), 12).upper()
        domain.require(
            len(name) >= 2 and code.isalnum(),
            "Provide a branch name and alphanumeric code.",
        )
        before = domain.digest(w.data)
        branches = w.data.setdefault("branches", [])
        domain.require(
            r.data.get("operationalStatus", "Active")
            in ("Active", "Inactive", "Temporarily Closed", "Under Maintenance"),
            "Choose a valid branch operational status.",
        )
        domain.require(
            not any(b["code"] == code for b in branches),
            "This branch code already exists.",
        )
        branches.append(
            dict(
                id=domain.ref("BR"),
                name=name,
                code=code,
                department=domain.string(r.data.get("department"), 80),
                address=domain.string(r.data.get("address"), 300),
                state=domain.string(r.data.get("state"), 80),
                district=domain.string(r.data.get("district"), 80),
                city=domain.string(r.data.get("city"), 80),
                pinCode=domain.string(r.data.get("pinCode"), 12),
                contactNumber=domain.string(r.data.get("contactNumber"), 24),
                email=domain.string(r.data.get("email"), 254),
                regionalManager=domain.string(r.data.get("regionalManager"), 80),
                branchManager=domain.string(r.data.get("branchManager"), 80),
                establishmentDate=domain.string(r.data.get("establishmentDate"), 10),
                operationalStatus=r.data.get("operationalStatus", "Active"),
                active=True,
            )
        )
        log(w, me, "Branch created", code, name, before)
        return Response(
            {"data": snapshot(w, actor), "message": "Branch created."}, status=201
        )


class RoleDefinitions(Resource):
    def get(self, r):
        d = self.state(r)
        domain.require(
            "roles.manage" in d["capabilities"],
            "Permission management requires super administration.",
            403,
        )
        return Response({"templates": d["roleCatalog"], "roles": d["roleDefinitions"]})

    @transaction.atomic
    def post(self, r):
        wid, actor = r.lending_identity
        w = Workspace.objects.select_for_update().get(pk=wid)
        me = access.authorize(w.data, actor, "roles.manage")
        name = domain.string(r.data.get("name"), 60)
        base = domain.string(r.data.get("base"), 60)
        perms = r.data.get("permissions")
        domain.require(
            base
            in (
                "Loan Officer",
                "Credit Manager",
                "Finance Manager",
                "Branch Manager",
                "Customer Support Executive",
            ),
            "Choose a limited operational role template.",
        )
        domain.require(
            isinstance(perms, list)
            and all(isinstance(p, str) for p in perms)
            and set(perms) <= access.CAPS[base],
            "Permissions cannot exceed the role template.",
        )
        domain.require(
            "dashboard.read" in perms and len(name) >= 3 and name not in access.CAPS,
            "Use a unique role name and include dashboard access.",
        )
        roles = w.data.setdefault("roleDefinitions", [])
        domain.require(
            not any(x["name"].lower() == name.lower() for x in roles),
            "Role name is already in use.",
        )
        before = domain.digest(w.data)
        roles.append(
            {
                "id": domain.ref("ROLE"),
                "name": name,
                "base": base,
                "permissions": sorted(set(perms)),
                "createdAt": domain.now(),
                "createdBy": me["name"],
            }
        )
        log(
            w,
            me,
            "Custom role created",
            name,
            "Base: " + base + "; permissions: " + ", ".join(sorted(set(perms))),
            before,
        )
        return Response(
            {
                "data": snapshot(w, actor),
                "message": "Custom role created with bounded permissions.",
            },
            status=201,
        )

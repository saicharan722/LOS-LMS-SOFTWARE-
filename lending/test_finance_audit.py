from datetime import timedelta
from decimal import Decimal

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from . import access, domain
from .authentication import create_credentials
from .models import (
    AutoDealer,
    AutoDisbursement,
    AutoEMISchedule,
    AutoLoanAccount,
    AutoLoanApplication,
    AutoLoanProduct,
    AutoPayment,
    AutoPaymentAllocation,
    AutoVehicle,
    DisbursementTransaction,
    FinanceEmployee,
    FinancePortalAuditEvent,
    FinanceRegistrationRequest,
    FinanceRegistrationInvitation,
    LoanDisbursement,
    Membership,
    Workspace,
)


class FinanceAuditPortalTests(TestCase):
    def setUp(self):
        cache.clear()
        self.api = APIClient()
        self.api.get("/")
        self.csrf = self.api.cookies["csrftoken"].value
        self.workspace, _ = Workspace.objects.get_or_create(
            id=domain.LIVE_ID, defaults={"data": domain.fixture(False)}
        )
        access.ensure(self.workspace.data, False)
        admin = domain.profile(
            "fda-test-admin", "FDA Test Administrator", "fda-admin@example.test", "Administrator"
        )
        admin["branch"] = "Hyderabad"
        self.workspace.data.setdefault("profiles", []).append(admin)
        self.workspace.save(update_fields=["data"])
        create_credentials(self.workspace, admin, "AdminStrongPassword2026")
        login = self.api.post(
            "/api/v1/auth/login/",
            {
                "email": "fda-admin@example.test",
                "password": "AdminStrongPassword2026",
                "role": "administrator",
            },
            format="json",
            HTTP_X_CSRFTOKEN=self.csrf,
        )
        self.assertEqual(login.status_code, 200, login.content)
        self.api.credentials(
            HTTP_AUTHORIZATION="Bearer " + login.json()["access"]
        )

    def registration_payload(self, **overrides):
        values = {
            "full_name": "Aarav Finance",
            "employee_id": "FDA-EMP-200",
            "email": "aarav.finance@example.test",
            "mobile": "9876543210",
            "department": "Finance Department",
            "designation": "CFO",
            "branch": "Hyderabad",
            "reporting_manager": "Board of Directors",
            "password": "FinanceStrongPassword2026",
            "confirm_password": "FinanceStrongPassword2026",
            "terms_accepted": True,
        }
        values.update(overrides)
        return values

    def submit_registration(self, **overrides):
        return self.api.post(
            "/api/v1/finance-audit/registrations/",
            self.registration_payload(**overrides),
            format="json",
            HTTP_X_CSRFTOKEN=self.csrf,
        )

    def approve_registration(self, registration):
        response = self.api.post(
            f"/api/v1/finance-audit/registrations/{registration.pk}/approve/",
            {"review_notes": "Verified by authorized administrator."},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response

    def login_employee(self, email, password, role="finance_audit"):
        client = APIClient()
        client.get("/")
        csrf = client.cookies["csrftoken"].value
        response = client.post(
            "/api/v1/auth/login/",
            {"email": email, "password": password, "role": role},
            format="json",
            HTTP_X_CSRFTOKEN=csrf,
        )
        self.assertEqual(response.status_code, 200, response.content)
        client.credentials(HTTP_AUTHORIZATION="Bearer " + response.json()["access"])
        return client

    def create_finance_records(self, owner):
        product = AutoLoanProduct.objects.create(
            workspace=self.workspace,
            code="FDA-TEST-PRODUCT",
            name="FDA Test Vehicle Loan",
            product_type="new_car",
            minimum_amount=100000,
            maximum_amount=2000000,
            interest_rate=9,
            minimum_tenure_months=12,
            maximum_tenure_months=84,
            processing_fee_percent=1,
        )
        dealer = AutoDealer.objects.create(
            workspace=self.workspace,
            code="FDA-TEST-DEALER",
            name="FDA Test Dealer",
            status="verified",
            contact_name="Test Contact",
            contact_phone="9000000000",
            branch="Hyderabad",
        )
        vehicle = AutoVehicle.objects.create(
            workspace=self.workspace,
            owner=owner,
            category="new_car",
            manufacturer="Sample",
            model="Test Vehicle",
            manufacturing_year=2025,
            condition="new",
            fuel_type="petrol",
            on_road_price=Decimal("1250000"),
            invoice_value=Decimal("1200000"),
            dealer=dealer,
        )
        application = AutoLoanApplication.objects.create(
            workspace=self.workspace,
            product=product,
            vehicle=vehicle,
            dealer=dealer,
            owner=owner,
            branch="Hyderabad",
            employment_type="salaried",
            monthly_net_income=Decimal("90000"),
            requested_amount=Decimal("900000"),
            requested_tenure_months=60,
            down_payment=Decimal("350000"),
            status="disbursed",
        )
        account = AutoLoanAccount.objects.create(
            workspace=self.workspace,
            application=application,
            principal=Decimal("900000"),
            outstanding_principal=Decimal("850000"),
            interest_rate=Decimal("9"),
            tenure_months=60,
            disbursed_on=timezone.localdate() - timedelta(days=30),
            first_emi_date=timezone.localdate() - timedelta(days=1),
            maturity_date=timezone.localdate() + timedelta(days=365),
        )
        schedule = AutoEMISchedule.objects.create(
            account=account,
            installment_number=1,
            due_date=timezone.localdate() - timedelta(days=1),
            opening_balance=Decimal("900000"),
            emi_amount=Decimal("20000"),
            principal_component=Decimal("15000"),
            interest_component=Decimal("5000"),
            closing_balance=Decimal("885000"),
        )
        payment = AutoPayment.objects.create(
            workspace=self.workspace,
            account=account,
            idempotency_key="fda-test-emi-payment-001",
            bank_reference="FDA-TEST-UTR-001",
            amount=Decimal("20000"),
            method="upi",
            status="settled",
            received_at=timezone.now(),
        )
        AutoDisbursement.objects.create(
            workspace=self.workspace,
            application=application,
            amount=Decimal("900000"),
            bank_reference="FDA-TEST-DISBURSEMENT-001",
            settled_on=timezone.localdate(),
            confirmed_by="fda-test-finance",
        )
        case = LoanDisbursement.objects.create(
            workspace=self.workspace,
            application=application,
            application_reference=application.application_number,
            branch="Hyderabad",
            owner=owner,
            status="approved",
            approved_amount=Decimal("900000"),
            final_disbursement_amount=Decimal("900000"),
        )
        DisbursementTransaction.objects.create(
            case=case,
            idempotency_key="fda-test-provider-attempt-001",
            amount=Decimal("900000"),
            status="failed",
            is_sandbox=False,
            created_by="fda-test-finance",
        )
        return application, account, schedule, payment

    def test_registration_is_pending_until_authorized_approval_then_uses_jwt(self):
        submitted = self.submit_registration()
        self.assertEqual(submitted.status_code, 201, submitted.content)
        request_id = submitted.json()["request_id"]
        self.assertTrue(submitted.json()["recovery_key"])
        self.assertFalse(
            Membership.objects.filter(user__username="aarav.finance@example.test").exists()
        )

        registration = FinanceRegistrationRequest.objects.get(pk=request_id)
        self.assertEqual(registration.status, "pending")
        pending_client = APIClient()
        pending_client.get("/")
        pending_csrf = pending_client.cookies["csrftoken"].value
        pending_login = pending_client.post(
            "/api/v1/auth/login/",
            {
                "email": registration.email,
                "password": "FinanceStrongPassword2026",
                "role": "finance_audit",
            },
            format="json",
            HTTP_X_CSRFTOKEN=pending_csrf,
        )
        self.assertEqual(pending_login.status_code, 401)
        self.assertIn("requires authorized account approval", pending_login.json()["error"])

        self.approve_registration(registration)
        registration.refresh_from_db()
        self.assertEqual(registration.status, "approved")
        self.assertEqual(registration.password_hash, "")
        self.assertTrue(
            FinanceEmployee.objects.filter(
                membership__user__username="aarav.finance@example.test",
                designation="CFO",
                branch="Hyderabad",
            ).exists()
        )

        employee = self.login_employee(
            "aarav.finance@example.test", "FinanceStrongPassword2026"
        )
        portal = employee.get("/api/v1/auth/finance-audit/access/")
        self.assertEqual(portal.status_code, 200, portal.content)
        self.assertEqual(portal.json()["role"], "CFO")

    def test_admin_invitation_activates_only_its_pending_registration_once(self):
        submitted = self.submit_registration()
        registration = FinanceRegistrationRequest.objects.get(
            pk=submitted.json()["request_id"]
        )
        issued = self.api.post(
            f"/api/v1/finance-audit/registrations/{registration.pk}/invite/",
            {},
            format="json",
        )
        self.assertEqual(issued.status_code, 201, issued.content)
        self.assertIn("#invite=", issued.json()["invitation_url"])
        self.assertFalse(
            Membership.objects.filter(user__username=registration.email).exists()
        )
        invitation = FinanceRegistrationInvitation.objects.get(
            registration=registration
        )
        self.assertIsNone(invitation.used_at)

        token = issued.json()["invitation_url"].split("#invite=", 1)[1]
        invitee = APIClient()
        invitee.get("/")
        csrf = invitee.cookies["csrftoken"].value
        accepted = invitee.post(
            "/api/v1/finance-audit/invitations/accept/",
            {"token": token},
            format="json",
            HTTP_X_CSRFTOKEN=csrf,
        )
        self.assertEqual(accepted.status_code, 200, accepted.content)
        self.assertTrue(accepted.json()["activated"])
        registration.refresh_from_db()
        invitation.refresh_from_db()
        self.assertEqual(registration.status, "approved")
        self.assertIsNotNone(invitation.used_at)
        self.assertTrue(
            FinanceEmployee.objects.filter(
                membership__user__username=registration.email
            ).exists()
        )

        replay = invitee.post(
            "/api/v1/finance-audit/invitations/accept/",
            {"token": token},
            format="json",
            HTTP_X_CSRFTOKEN=csrf,
        )
        self.assertEqual(replay.status_code, 400)
        self.login_employee(registration.email, "FinanceStrongPassword2026")

    def test_public_employee_registration_cannot_self_assign_a_finance_role(self):
        response = self.api.post(
            "/api/v1/auth/employee/register/",
            {
                "email": "unapproved.cfo@example.test",
                "password": "FinanceStrongPassword2026",
                "confirm_password": "FinanceStrongPassword2026",
                "name": "Unapproved CFO",
                "role": "cfo",
                "employee_id": "FDA-UNAPPROVED",
            },
            format="json",
            HTTP_X_CSRFTOKEN=self.csrf,
        )
        self.assertEqual(response.status_code, 403, response.content)
        self.assertFalse(
            Membership.objects.filter(
                user__username="unapproved.cfo@example.test"
            ).exists()
        )

    def test_dashboard_and_integrations_use_scoped_relational_loan_data(self):
        request = self.submit_registration()
        self.assertEqual(request.status_code, 201, request.content)
        registration = FinanceRegistrationRequest.objects.get(
            pk=request.json()["request_id"]
        )
        self.approve_registration(registration)
        employee = self.login_employee(
            "aarav.finance@example.test", "FinanceStrongPassword2026"
        )
        self.create_finance_records(
            FinanceEmployee.objects.get(membership__user__username="aarav.finance@example.test").membership.actor
        )

        dashboard = employee.get("/api/v1/finance-audit/dashboard/")
        self.assertEqual(dashboard.status_code, 200, dashboard.content)
        self.assertEqual(dashboard.json()["mode"], "LIVE")
        self.assertEqual(dashboard.json()["kpis"]["successful_disbursements"], 1)
        self.assertEqual(
            dashboard.json()["kpis"]["total_disbursed_amount"], "900000.00"
        )
        self.assertEqual(dashboard.json()["kpis"]["total_emi_collections"], "20000.00")
        self.assertEqual(dashboard.json()["kpis"]["pending_emi_installments"], 1)
        self.assertEqual(dashboard.json()["kpis"]["failed_transactions"], 1)

        disbursements = employee.get("/api/v1/finance-audit/disbursements/")
        self.assertEqual(disbursements.status_code, 200, disbursements.content)
        self.assertEqual(disbursements.json()["count"], 1)
        self.assertEqual(disbursements.json()["results"][0]["status"], "approved")
        self.assertEqual(
            employee.post("/api/v1/finance-audit/disbursements/", {}, format="json").status_code,
            405,
        )

        collections = employee.get("/api/v1/finance-audit/emi-collections/")
        self.assertEqual(collections.status_code, 200, collections.content)
        self.assertEqual(collections.json()["payments"]["count"], 1)
        self.assertTrue(
            collections.json()["payments"]["results"][0]["account_number"].startswith("••••")
        )
        outside_branch = employee.get(
            "/api/v1/finance-audit/dashboard/?branch=Pune%20City"
        )
        self.assertEqual(outside_branch.status_code, 200, outside_branch.content)

    def test_demo_portal_seeds_sample_disbursement_and_emi_records_once(self):
        demo_client = APIClient()
        demo_client.get("/")
        demo_login = demo_client.post("/api/v1/auth/demo/", {}, format="json")
        self.assertEqual(demo_login.status_code, 200, demo_login.content)
        demo_client.credentials(
            HTTP_AUTHORIZATION="Bearer " + demo_login.json()["access"]
        )
        registrations = demo_client.get(
            "/api/v1/finance-audit/registrations/review/"
        )
        self.assertEqual(registrations.status_code, 403)
        self.assertIn("only in the live institution workspace", registrations.json()["error"])
        initial_dashboard = demo_client.get("/api/v1/finance-audit/dashboard/")
        self.assertEqual(initial_dashboard.status_code, 200, initial_dashboard.content)
        initial_advance_transactions = demo_client.get(
            "/api/v1/finance/advance-emi/transactions/"
        )
        self.assertEqual(
            initial_advance_transactions.status_code,
            200,
            initial_advance_transactions.content,
        )
        initial_advance_audit = demo_client.get("/api/v1/audit/advance-emi/logs/")
        self.assertEqual(
            initial_advance_audit.status_code, 200, initial_advance_audit.content
        )
        switched = demo_client.post(
            "/api/v1/workspace/role/",
            {"role": "Finance Manager"},
            format="json",
        )
        self.assertEqual(switched.status_code, 200, switched.content)
        demo_client.credentials(
            HTTP_AUTHORIZATION="Bearer " + switched.json()["access"]
        )
        demo_workspace = Workspace.objects.filter(demo=True).latest("created_at")

        dashboard = demo_client.get("/api/v1/finance-audit/dashboard/")
        self.assertEqual(dashboard.status_code, 200, dashboard.content)
        self.assertEqual(dashboard.json()["mode"], "DEMO")
        self.assertEqual(dashboard.json()["kpis"]["successful_disbursements"], 1)
        self.assertEqual(dashboard.json()["kpis"]["pending_financial_approvals"], 2)
        self.assertEqual(dashboard.json()["kpis"]["pending_disbursement_payments"], 1)
        self.assertEqual(dashboard.json()["kpis"]["failed_transactions"], 1)
        self.assertEqual(dashboard.json()["kpis"]["total_emi_collections"], "60000.00")
        self.assertEqual(dashboard.json()["kpis"]["pending_emi_installments"], 1)

        disbursements = demo_client.get("/api/v1/finance-audit/disbursements/")
        self.assertEqual(disbursements.status_code, 200, disbursements.content)
        self.assertEqual(disbursements.json()["count"], 4)
        self.assertTrue(
            all(item["demo_only"] for item in disbursements.json()["results"])
        )
        collections = demo_client.get("/api/v1/finance-audit/emi-collections/")
        self.assertEqual(collections.status_code, 200, collections.content)
        self.assertEqual(collections.json()["payments"]["count"], 2)
        self.assertEqual(collections.json()["due_installments"]["count"], 1)
        advance_transactions = demo_client.get(
            "/api/v1/finance/advance-emi/transactions/"
        )
        self.assertEqual(advance_transactions.status_code, 200, advance_transactions.content)
        advance_rows = advance_transactions.json()["results"]
        self.assertEqual(len(advance_rows), 1)
        self.assertEqual(advance_rows[0]["status"], "settled")
        self.assertEqual(advance_rows[0]["amount"], "40000.00")
        self.assertCountEqual(advance_rows[0]["installment_numbers"], [3, 4])
        self.assertTrue(advance_rows[0]["application_reference"].startswith("FDA-DEMO-"))
        advance_audit = demo_client.get("/api/v1/audit/advance-emi/logs/")
        self.assertEqual(advance_audit.status_code, 200, advance_audit.content)
        self.assertEqual(
            {item["event"] for item in advance_audit.json()["results"]},
            {"advance_emi_payment_initiated", "advance_emi_payment_settled"},
        )

        demo_client.get("/api/v1/finance-audit/dashboard/")
        self.assertEqual(
            AutoLoanApplication.objects.filter(workspace=demo_workspace).count(),
            4,
        )
        self.assertEqual(
            AutoPayment.objects.filter(
                workspace=demo_workspace, payment_type="advance"
            ).count(),
            1,
        )
        self.assertEqual(
            AutoPaymentAllocation.objects.filter(
                payment__workspace=demo_workspace, payment__payment_type="advance"
            ).count(),
            2,
        )
        self.assertEqual(
            FinancePortalAuditEvent.objects.filter(
                workspace=demo_workspace, event__startswith="advance_emi_"
            ).count(),
            2,
        )
        self.assertFalse(
            AutoLoanProduct.objects.filter(
                workspace=self.workspace, code="fda-demo-auto-loan"
            ).exists()
        )

    def test_branch_limited_auditor_cannot_query_another_branch(self):
        auditor = domain.profile(
            "fda-test-auditor",
            "FDA Test Auditor",
            "fda-auditor@example.test",
            "Internal Auditor",
        )
        auditor["branch"] = "Hyderabad"
        self.workspace.data.setdefault("profiles", []).append(auditor)
        self.workspace.save(update_fields=["data"])
        create_credentials(self.workspace, auditor, "AuditorStrongPassword2026")
        employee = self.login_employee(
            "fda-auditor@example.test", "AuditorStrongPassword2026"
        )

        same_branch = employee.get(
            "/api/v1/finance-audit/dashboard/?branch=Mumbai%20Central"
        )
        self.assertEqual(same_branch.status_code, 200, same_branch.content)
        other_branch = employee.get(
            "/api/v1/finance-audit/disbursements/?branch=Pune%20City"
        )
        self.assertEqual(other_branch.status_code, 403)

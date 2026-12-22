import hmac
import hashlib
import json
import os
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from . import access, domain
from .authentication import create_credentials
from .models import (
    AutoEMISchedule,
    AutoLoanAccount,
    AutoLoanApplication,
    AutoLoanProduct,
    AutoVehicle,
    AutoApproval,
    AutoPayment,
    AutoPaymentAllocation,
    AutoPaymentAttempt,
    ForeclosureRequest,
    LoanClosure,
    LoanCertificate,
    NOCRequest,
    LoanSanctionLetter,
    AutoSanction,
    PrivateDocument,
    Workspace,
)


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class ForeclosureClosureTests(TestCase):
    def setUp(self):
        cache.clear()
        self.api = APIClient()
        self.api.get("/")
        self.csrf = self.api.cookies["csrftoken"].value
        self.workspace = Workspace.objects.create(demo=False, data=domain.fixture(False))
        access.ensure(self.workspace.data, False)
        self.customer = domain.profile("fc-customer", "Foreclosure Customer", "fc-customer@example.test")
        self.finance = domain.profile("fc-finance", "Foreclosure Finance", "fc-finance@example.test")
        self.finance["role"] = "Finance Manager"
        self.finance["branch"] = "Hyderabad"
        self.branch_manager = domain.profile(
            "fc-branch-manager",
            "Foreclosure Branch Manager",
            "fc-branch-manager@example.test",
        )
        self.branch_manager["role"] = "Branch Manager"
        self.branch_manager["branch"] = "Hyderabad"
        self.credit_manager = domain.profile(
            "fc-credit-manager",
            "Foreclosure Credit Manager",
            "fc-credit-manager@example.test",
        )
        self.credit_manager["role"] = "Credit Manager"
        self.credit_manager["branch"] = "Hyderabad"
        self.workspace.data.setdefault("profiles", []).append(self.customer)
        self.workspace.data.setdefault("profiles", []).append(self.finance)
        self.workspace.data["profiles"].extend([self.branch_manager, self.credit_manager])
        self.workspace.save(update_fields=["data"])
        create_credentials(self.workspace, self.customer, "ForeclosurePassword2026")
        create_credentials(self.workspace, self.finance, "ForeclosureFinance2026")
        create_credentials(self.workspace, self.branch_manager, "ForeclosureBranch2026")
        create_credentials(self.workspace, self.credit_manager, "ForeclosureCredit2026")
        self.client_login(self.customer, "ForeclosurePassword2026", "customer")
        product = AutoLoanProduct.objects.create(
            workspace=self.workspace,
            code="FC-TEST",
            name="Foreclosure Test",
            product_type="new_car",
            minimum_amount=100000,
            maximum_amount=2000000,
            interest_rate=9,
            interest_type="fixed",
            minimum_tenure_months=12,
            maximum_tenure_months=84,
            foreclosure_charges={"mode":"fixed","fixed_amount":"1000","gst_applicable":True,"gst_percent":"18"},
        )
        vehicle = AutoVehicle.objects.create(
            workspace=self.workspace,
            owner=self.customer["id"],
            category="new_car",
            manufacturer="Varun",
            model="Test",
            manufacturing_year=2025,
            condition="new",
            fuel_type="petrol",
            on_road_price=Decimal("900000"),
            invoice_value=Decimal("850000"),
            registration_number="TS09FC1234",
            vin="CHASSIS-FC-1",
            engine_number="ENGINE-FC-1",
        )
        application = AutoLoanApplication.objects.create(
            workspace=self.workspace,
            product=product,
            vehicle=vehicle,
            owner=self.customer["id"],
            branch="Hyderabad",
            employment_type="salaried",
            monthly_net_income=Decimal("80000"),
            requested_amount=Decimal("600000"),
            requested_tenure_months=48,
            down_payment=Decimal("100000"),
            status="disbursed",
        )
        self.application = application
        self.account = AutoLoanAccount.objects.create(
            workspace=self.workspace,
            application=application,
            principal=Decimal("500000"),
            outstanding_principal=Decimal("200000"),
            interest_rate=Decimal("9"),
            tenure_months=48,
            disbursed_on=timezone.localdate()-timedelta(days=365),
            first_emi_date=timezone.localdate()-timedelta(days=335),
            maturity_date=timezone.localdate()+timedelta(days=1100),
        )
        for number in (1,2,3):
            AutoEMISchedule.objects.create(
                account=self.account,
                installment_number=number,
                due_date=timezone.localdate()-timedelta(days=30*(4-number)),
                opening_balance=Decimal("300000"),
                emi_amount=Decimal("15000"),
                principal_component=Decimal("12000"),
                interest_component=Decimal("3000"),
                closing_balance=Decimal("285000"),
                paid_amount=Decimal("15000"),
                status="paid",
            )
        for number in (4,5):
            AutoEMISchedule.objects.create(
                account=self.account,
                installment_number=number,
                due_date=timezone.localdate()+timedelta(days=30*(number-3)),
                opening_balance=Decimal("200000"),
                emi_amount=Decimal("15000"),
                principal_component=Decimal("12000"),
                interest_component=Decimal("3000"),
                closing_balance=Decimal("188000"),
            )

    def client_login(self, profile, password, role):
        login = self.api.post("/api/v1/auth/login/", {"email":profile["email"],"password":password,"role":role}, format="json")
        self.assertEqual(login.status_code,200,login.content)
        self.api.credentials(HTTP_AUTHORIZATION="Bearer "+login.json()["access"])
        return login

    def request_foreclosure(self):
        return self.api.post("/api/lms/foreclosure/request/", {
            "loan_account_number": self.account.account_number,
            "foreclosure_reason": "Customer chose to close the loan early.",
            "contact_number": "9999999999",
            "email": self.customer["email"],
        }, format="json")

    def close_account(self, closure_type="normal", verified_payment=True):
        closure = LoanClosure.objects.create(
            workspace=self.workspace,
            loan_account=self.account,
            closure_reference=f"LC/NOC-TEST-{LoanClosure.objects.count()+1}",
            closure_type=closure_type,
            final_outstanding=Decimal("0"),
            closure_status="closed",
            approved_by="fc-finance",
            closure_date=timezone.localdate(),
        )
        self.account.status = "closed"
        self.account.outstanding_principal = Decimal("0")
        self.account.save(update_fields=["status", "outstanding_principal"])
        for schedule in self.account.schedule.all():
            schedule.paid_amount = schedule.emi_amount
            schedule.status = "paid"
            schedule.save(update_fields=["paid_amount", "status"])
        if verified_payment:
            self.record_verified_payment()
        return closure

    def record_verified_payment(self):
        return AutoPayment.objects.create(
            workspace=self.workspace,
            account=self.account,
            idempotency_key="final-payment-" + self.account.account_number,
            provider_payment_id="pay-final-" + self.account.account_number,
            amount=Decimal("15000"),
            method="gateway",
            status="settled",
            received_at=timezone.now(),
        )

    def test_noc_request_requires_full_closure_and_authorized_approval(self):
        eligibility = self.api.get(
            f"/api/lms/accounts/{self.account.account_number}/noc-eligibility/"
        )
        self.assertEqual(eligibility.status_code, 200)
        self.assertFalse(eligibility.json()["eligible"])

        closure = self.close_account(verified_payment=False)
        eligibility = self.api.get(
            f"/api/lms/accounts/{self.account.account_number}/noc-eligibility/"
        )
        self.assertEqual(eligibility.status_code, 200)
        self.assertFalse(eligibility.json()["eligible"])
        self.assertFalse(eligibility.json()["verified_final_payment"])

        self.record_verified_payment()
        eligibility = self.api.get(
            f"/api/lms/accounts/{self.account.account_number}/noc-eligibility/"
        )
        self.assertEqual(eligibility.status_code, 200)
        self.assertTrue(eligibility.json()["eligible"])

        requested = self.api.post(
            f"/api/lms/accounts/{self.account.account_number}/noc-request/",
            {"remarks": "Please issue the NOC for RTO procedures."},
            format="json",
        )
        self.assertEqual(requested.status_code, 201, requested.content)
        item = NOCRequest.objects.get(pk=requested.json()["request_id"])
        login = self.api.post(
            "/api/v1/auth/login/",
            {
                "email": self.finance["email"],
                "password": "ForeclosureFinance2026",
                "role": "finance_manager",
            },
            format="json",
        )
        self.assertEqual(login.status_code, 200, login.content)
        self.api.credentials(HTTP_AUTHORIZATION="Bearer " + login.json()["access"])
        verified = self.api.post(
            f"/api/lms/noc-requests/{item.pk}/verify/",
            {},
            format="json",
        )
        self.assertEqual(verified.status_code, 200, verified.content)

        generated = self.api.post(
            "/api/lms/certificates/generate-noc/",
            {"closure_id": closure.pk},
            format="json",
        )
        self.assertEqual(generated.status_code, 409)

        self.client_login(self.branch_manager, "ForeclosureBranch2026", "branch_manager")
        approved = self.api.post(
            f"/api/lms/noc-requests/{item.pk}/approve/",
            {},
            format="json",
        )
        self.assertEqual(approved.status_code, 200, approved.content)
        self.client_login(
            self.finance,
            "ForeclosureFinance2026",
            "finance_manager",
        )
        generated = self.api.post(
            "/api/lms/certificates/generate-noc/",
            {"closure_id": closure.pk},
            format="json",
        )
        self.assertEqual(generated.status_code, 201, generated.content)
        certificate = LoanCertificate.objects.get(pk=generated.json()["certificate_id"])
        self.assertTrue(certificate.certificate_number.startswith("PFS/NOC/"))
        self.assertIsNotNone(certificate.issued_at)
        download = self.api.get(
            f"/api/lms/certificates/{certificate.pk}/download/"
        )
        self.assertEqual(download.status_code, 200)
        pdf_bytes = b"".join(download.streaming_content)
        self.assertTrue(pdf_bytes.startswith(b"%PDF-"))
        self.assertIn(b"POTLA FINANCE SOLUTIONS", pdf_bytes)
        certificate.refresh_from_db()
        self.assertRegex(certificate.document_hash, r"^[a-f0-9]{64}$")
        verified = self.api.get(
            f"/api/lms/certificates/verify/{certificate.verification_token}/"
        )
        self.assertEqual(verified.status_code, 200, verified.content)
        self.assertEqual(verified.json()["status"], "VALID")
        self.assertNotIn("account_number", verified.json())

        stored = PrivateDocument.objects.get(reference=certificate.document_file)
        stored.content = b"modified certificate"
        stored.save(update_fields=["content"])
        tampered = self.api.get(
            f"/api/lms/certificates/{certificate.pk}/download/"
        )
        self.assertEqual(tampered.status_code, 409)

    def test_sanction_letter_uses_potla_identity_and_integrity_checks(self):
        AutoSanction.objects.create(
            application=self.application,
            approved_amount=Decimal("500000"),
            interest_rate=Decimal("9"),
            tenure_months=48,
            terms="Approved terms from the credit record.",
            issued_by="fc-credit-manager",
            expires_at=timezone.localdate() + timedelta(days=30),
        )
        AutoApproval.objects.create(
            application=self.application,
            level=1,
            actor=self.credit_manager["id"],
            role="Credit Manager",
            decision="approved",
            remarks="Credit approval recorded.",
        )
        self.client_login(
            self.credit_manager,
            "ForeclosureCredit2026",
            "credit_manager",
        )
        issued = self.api.post(
            f"/api/loans/{self.application.application_number}/generate-sanction-letter/",
            {},
            format="json",
        )
        self.assertEqual(issued.status_code, 201, issued.content)
        self.assertTrue(issued.json()["sanction_letter_number"].startswith("PFS/SL/"))

        downloaded = self.api.get(
            f"/api/loans/{self.application.application_number}/sanction-letter/"
        )
        self.assertEqual(downloaded.status_code, 200)
        pdf_bytes = b"".join(downloaded.streaming_content)
        self.assertTrue(pdf_bytes.startswith(b"%PDF-"))
        self.assertIn(b"POTLA FINANCE SOLUTIONS", pdf_bytes)
        letter = LoanSanctionLetter.objects.get(pk=issued.json()["letter_id"])
        self.assertRegex(letter.document_hash, r"^[a-f0-9]{64}$")
        verified = self.api.get(
            f"/api/documents/verify/{issued.json()['verification_token']}/"
        )
        self.assertEqual(verified.status_code, 200, verified.content)
        self.assertTrue(verified.json()["valid"])
        self.assertNotIn("application_number", verified.json())

        stored = PrivateDocument.objects.get(reference=letter.document_file)
        stored.content = b"modified sanction letter"
        stored.save(update_fields=["content"])
        tampered = self.api.get(
            f"/api/loans/{self.application.application_number}/sanction-letter/"
        )
        self.assertEqual(tampered.status_code, 409)

    def test_customer_can_list_only_issued_owned_sanction_letters(self):
        AutoSanction.objects.create(
            application=self.application,
            approved_amount=Decimal("500000"),
            interest_rate=Decimal("9"),
            tenure_months=48,
            terms="Approved terms from the credit record.",
            issued_by=self.credit_manager["id"],
            expires_at=timezone.localdate() + timedelta(days=30),
        )
        AutoApproval.objects.create(
            application=self.application,
            level=1,
            actor=self.credit_manager["id"],
            role="Credit Manager",
            decision="approved",
            remarks="Credit approval recorded.",
        )
        letter = LoanSanctionLetter.objects.create(
            workspace=self.workspace,
            application=self.application,
            reference_number="PFS-SL-REF/TEST/000001",
            sanction_letter_number="PFS/SL/TEST/000001",
            verification_token="test-sanction-customer-token-000001",
            issued_by=self.credit_manager["id"],
            expires_at=timezone.localdate() + timedelta(days=30),
        )

        result = self.api.get("/api/lms/customer/sanction-letters/")
        self.assertEqual(result.status_code, 200, result.content)
        self.assertEqual(result.json()["count"], 1)
        self.assertEqual(
            result.json()["results"][0]["application_number"],
            self.application.application_number,
        )
        self.assertEqual(
            result.json()["results"][0]["sanction_letter_number"],
            letter.sanction_letter_number,
        )
        self.assertTrue(result.json()["results"][0]["letter_available"])
        self.assertEqual(result.json()["results"][0]["sanctioned_amount"], "500000.00")

        self.application.owner = "another-customer"
        self.application.save(update_fields=["owner"])
        hidden = self.api.get("/api/lms/customer/sanction-letters/")
        self.assertEqual(hidden.status_code, 200, hidden.content)
        self.assertEqual(hidden.json()["count"], 0)

    def test_customer_repayment_schedule_uses_ledger_and_supports_pdf(self):
        result = self.api.get("/api/lms/customer/repayment-schedules/")
        self.assertEqual(result.status_code, 200, result.content)
        self.assertEqual(result.json()["count"], 1)
        account = result.json()["results"][0]
        self.assertEqual(account["account_number"], self.account.account_number)
        self.assertEqual(account["outstanding_principal"], "200000.00")
        self.assertEqual(len(account["schedule"]), 5)
        self.assertEqual(account["schedule"][0]["status"], "Paid")
        self.assertEqual(account["schedule"][3]["status"], "Upcoming")
        self.assertEqual(account["schedule"][0]["opening_principal"], "300000.00")

        pdf = self.api.get(
            f"/api/lms/customer/accounts/{self.account.account_number}/repayment-schedule/pdf/"
        )
        self.assertEqual(pdf.status_code, 200)
        self.assertTrue(b"".join(pdf.streaming_content).startswith(b"%PDF-"))

        pending_payment = AutoPayment.objects.create(
            workspace=self.workspace,
            account=self.account,
            idempotency_key="bounced-emi-test",
            amount=Decimal("15000"),
            method="nach",
            status="pending",
        )
        AutoPaymentAttempt.objects.create(
            payment=pending_payment,
            provider_payment_id="pay-bounced-emi-test",
            amount=Decimal("15000"),
            status="failed",
            failure_reason="Bank mandate bounce confirmed.",
        )
        AutoPaymentAllocation.objects.create(
            payment=pending_payment,
            installment=self.account.schedule.get(installment_number=4),
            amount=Decimal("15000"),
            allocation_status="reserved",
        )
        refreshed = self.api.get("/api/lms/customer/repayment-schedules/")
        self.assertEqual(
            refreshed.json()["results"][0]["schedule"][3]["status"],
            "Bounced",
        )

        self.application.owner = "another-customer"
        self.application.save(update_fields=["owner"])
        denied = self.api.get(
            f"/api/lms/customer/accounts/{self.account.account_number}/repayment-schedule/pdf/"
        )
        self.assertEqual(denied.status_code, 404)

    def test_partial_emi_is_not_noc_eligible(self):
        self.close_account()
        schedule = self.account.schedule.get(installment_number=1)
        schedule.paid_amount = Decimal("100.00")
        schedule.status = "partial"
        schedule.save(update_fields=["paid_amount", "status"])
        response = self.api.get(
            f"/api/lms/accounts/{self.account.account_number}/noc-eligibility/"
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["eligible"])
        self.assertTrue(response.json()["unpaid_emis"])

    def test_settlement_closure_cannot_receive_noc(self):
        settlement_closure = self.close_account("settlement")
        self.client_login(self.finance, "ForeclosureFinance2026", "finance_manager")
        generated = self.api.post(
            "/api/lms/certificates/generate-noc/",
            {"closure_id": settlement_closure.pk},
            format="json",
        )
        self.assertEqual(generated.status_code, 409)

    def test_request_calculation_and_expiry(self):
        created = self.request_foreclosure()
        self.assertEqual(created.status_code,201,created.content)
        login = self.api.post("/api/v1/auth/login/", {"email":self.finance["email"],"password":"ForeclosureFinance2026","role":"finance_manager"}, format="json")
        self.assertEqual(login.status_code,200,login.content)
        self.api.credentials(HTTP_AUTHORIZATION="Bearer "+login.json()["access"])
        calculate = self.api.post("/api/finance/foreclosure/calculate/", {"request_id":created.json()["request_id"]}, format="json")
        self.assertEqual(calculate.status_code,200,calculate.content)
        self.client_login(
            self.customer,
            "ForeclosurePassword2026",
            "customer",
        )
        statement_response = self.api.get(
            f'/api/lms/foreclosure/statement/{created.json()["request_id"]}/'
        )
        self.assertEqual(statement_response.status_code, 200, statement_response.content)
        self.assertEqual(
            statement_response.json()["company"],
            "POTLA FINANCE SOLUTIONS",
        )
        statement = ForeclosureRequest.objects.get(pk=created.json()["request_id"]).calculation
        self.assertEqual(statement.foreclosure_charges,Decimal("1000.00"))
        self.assertEqual(statement.applicable_tax,Decimal("180.00"))
        self.assertGreater(statement.total_payable,Decimal("200000"))

    def test_ownership_and_certificate_blocking(self):
        created = self.request_foreclosure()
        forbidden = self.api.post("/api/lms/loan-closure/complete/", {"account_number":self.account.account_number}, format="json")
        self.assertEqual(forbidden.status_code,403)
        request = ForeclosureRequest.objects.get(pk=created.json()["request_id"])
        request.request_status="approved"
        request.save(update_fields=["request_status"])
        login = self.api.post("/api/v1/auth/login/", {"email":self.finance["email"],"password":"ForeclosureFinance2026","role":"finance_manager"}, format="json")
        self.api.credentials(HTTP_AUTHORIZATION="Bearer "+login.json()["access"])
        closure = LoanClosure.objects.create(
            workspace=self.workspace,
            loan_account=self.account,
            closure_reference="LC/TEST/1",
            closure_type="foreclosure",
            final_outstanding=Decimal("1"),
            closure_status="approval_pending",
            source_foreclosure=request,
        )
        generated = self.api.post("/api/lms/certificates/generate-ndc/", {"closure_id":closure.pk}, format="json")
        self.assertEqual(generated.status_code,409)

    def test_payment_capture_is_idempotent(self):
        created = self.request_foreclosure()
        request = ForeclosureRequest.objects.get(pk=created.json()["request_id"])
        from .foreclosure import calculate_foreclosure
        calculate_foreclosure(request)
        request.request_status="approved"
        request.save(update_fields=["request_status"])
        amount_paise = int(request.calculation.total_payable * 100)
        capture = {
            "id": "pay_ForeclosureTest",
            "order_id": "order_ForeclosureTest",
            "status": "captured",
            "captured": True,
            "currency": "INR",
            "amount": amount_paise,
            "amount_refunded": 0,
            "method": "upi",
        }

        def provider_response(path, body=None):
            if path == "orders":
                return {
                    "id": "order_ForeclosureTest",
                    "amount": body["amount"],
                    "currency": "INR",
                    "status": "created",
                }
            if path == "payments/pay_ForeclosureTest":
                return capture
            raise AssertionError(f"Unexpected provider request: {path}")

        with patch.dict(os.environ, {
            "RAZORPAY_KEY_ID": "test",
            "RAZORPAY_KEY_SECRET": "secret",
            "RAZORPAY_WEBHOOK_SECRET": "hook",
        }), patch("lending.rest.closure.provider", side_effect=provider_response):
            initiated = self.api.post(
                "/api/lms/foreclosure/payment/initiate/",
                {"request_id": request.pk, "idempotency_key": "foreclosure-key-001"},
                format="json",
            )
            self.assertEqual(initiated.status_code, 201, initiated.content)
            signature = hmac.new(
                b"secret",
                b"order_ForeclosureTest|pay_ForeclosureTest",
                hashlib.sha256,
            ).hexdigest()
            body = {
                "razorpay_order_id": "order_ForeclosureTest",
                "razorpay_payment_id": "pay_ForeclosureTest",
                "razorpay_signature": signature,
            }
            confirmed = self.api.post(
                "/api/lms/foreclosure/payment/confirm/",
                body,
                format="json",
            )
            replay = self.api.post(
                "/api/lms/foreclosure/payment/confirm/",
                body,
                format="json",
            )
        self.assertEqual(confirmed.status_code, 200, confirmed.content)
        self.assertEqual(replay.status_code, 200, replay.content)
        self.assertTrue(replay.json()["duplicate"])

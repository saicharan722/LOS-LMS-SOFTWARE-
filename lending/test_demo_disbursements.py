import hashlib
import hmac
import json
import os
from copy import deepcopy
from datetime import timedelta
from decimal import Decimal
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from .models import (
    AutoApproval,
    AutoDealer,
    AutoDisbursement,
    AutoLoanAccount,
    AutoLoanApplication,
    AutoLoanProduct,
    AutoSanction,
    AutoVehicle,
    DemoBankLedger,
    DemoCentralBankAccount,
    DemoDisbursementBeneficiary,
    DemoDisbursementPayment,
    DemoDisbursementReceipt,
    DealerBankAccount,
    DealerDisbursement,
    DemoFinanceLedgerEntry,
    DemoLoanAccount,
    DemoLoanEMISchedule,
    DisbursementApproval,
    DisbursementHistory,
    DisbursementTransaction,
    LoanDisbursement,
    RazorpayWebhookEvent,
    Workspace,
)
from .rest.dealer_disbursements import encrypt_account


@override_settings(
    DEMO_ENABLED=True,
    DEMO_PAYMENTS_ENABLED=True,
    DEMO_LMS_ENABLED=False,
)
class DemoDisbursementTests(TestCase):
    def setUp(self):
        cache.clear()
        self.api = APIClient()
        self.api.get("/")
        demo = self.api.post("/api/v1/auth/demo/", {}, format="json")
        self.assertEqual(demo.status_code, 200, demo.content)
        self.api.credentials(
            HTTP_AUTHORIZATION="Bearer " + demo.json()["access"]
        )
        self.workspace = Workspace.objects.filter(demo=True).latest("created_at")
        finance = self.api.post(
            "/api/v1/workspace/role/",
            {"role": "Finance Manager"},
            format="json",
        )
        self.assertEqual(finance.status_code, 200, finance.content)
        self.api.credentials(
            HTTP_AUTHORIZATION="Bearer " + finance.json()["access"]
        )
        self.finance = finance.json()["data"]
        self.branch = self.finance["me"]["branch"]
        self.finance_id = self.finance["me"]["id"]
        self.credit_id = next(
            profile["id"]
            for profile in self.workspace.data["profiles"]
            if profile["role"] == "Credit Manager"
        )

    def switch_role(self, role):
        response = self.api.post(
            "/api/v1/workspace/role/", {"role": role}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.api.credentials(
            HTTP_AUTHORIZATION="Bearer " + response.json()["access"]
        )
        return response.json()["data"]

    def create_case(self, branch=None):
        branch = branch or self.branch
        product = AutoLoanProduct.objects.create(
            workspace=self.workspace,
            code="demo-disb-" + str(AutoLoanProduct.objects.count()),
            name="Demo Vehicle Loan",
            product_type="new_car",
            minimum_amount=100000,
            maximum_amount=2000000,
            interest_rate=9,
            minimum_tenure_months=12,
            maximum_tenure_months=84,
            processing_fee_percent=1.5,
        )
        dealer = AutoDealer.objects.create(
            workspace=self.workspace,
            code="DEMO-DEALER-" + str(AutoDealer.objects.count()),
            name="Varun Motors Sample",
            status="verified",
            contact_name="Sample Contact",
            contact_phone="9000000000",
            gstin="27ABCDE1234F1Z5",
            branch=branch,
        )
        vehicle = AutoVehicle.objects.create(
            workspace=self.workspace,
            owner="customer-demo",
            category="new_car",
            manufacturer="Sample Motors",
            model="Demo Sedan",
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
            owner="customer-demo",
            branch=branch,
            employment_type="salaried",
            monthly_net_income=Decimal("90000"),
            requested_amount=Decimal("900000"),
            requested_tenure_months=60,
            down_payment=Decimal("350000"),
            status="accepted",
        )
        AutoSanction.objects.create(
            application=application,
            approved_amount=Decimal("900000"),
            interest_rate=Decimal("9.000"),
            tenure_months=60,
            terms="Demo test sanction",
            issued_by=self.credit_id,
            expires_at=timezone.localdate() + timedelta(days=30),
            accepted_at=timezone.now(),
        )
        AutoApproval.objects.create(
            application=application,
            level=1,
            actor=self.credit_id,
            role="Credit Manager",
            decision="approved",
            remarks="Credit approval recorded.",
        )
        case = LoanDisbursement.objects.create(
            workspace=self.workspace,
            application=application,
            application_reference=application.application_number,
            branch=branch,
            owner=application.owner,
            status="approved",
            approved_amount=Decimal("900000"),
            final_disbursement_amount=Decimal("900000"),
            finance_verified_by=self.finance_id,
            finance_verified_at=timezone.now(),
            approval_reference="DAPR-DEMO-" + str(application.pk),
            approved_by="staff-branch",
            checklist={
                "finance": {
                    key: True
                    for key in (
                        "sanction_verified",
                        "rate_emi_verified",
                        "charges_verified",
                        "down_payment_confirmed",
                        "documents_verified",
                        "beneficiary_verified",
                    )
                },
                "branch": {
                    key: True
                    for key in (
                        "credit_approval",
                        "finance_verification",
                        "sanction_amount",
                        "kyc_verified",
                        "documents_executed",
                        "contribution_confirmed",
                        "vehicle_dealer_verified",
                        "dealer_bank_verified",
                        "insurance_vehicle_docs",
                        "conditions_clear",
                        "beneficiary_amount_match",
                    )
                },
            },
        )
        DisbursementApproval.objects.create(
            case=case,
            actor=case.approved_by,
            role="Branch Manager",
            decision="approved",
            amount=case.final_disbursement_amount,
            reference=case.approval_reference,
            remarks="Branch approval recorded.",
        )
        return case

    def beneficiary(self, case, details=None):
        payload = {
            "account_holder_name": "SAMPLE VARUN MOTORS",
            "bank_name": "SAMPLE DEMO BANK",
            "bank_branch": "SAMPLE DIGITAL BRANCH",
            "account_number": "SAMPLE000012345678",
            "confirm_account_number": "SAMPLE000012345678",
            "ifsc_code": "DEMO0000001",
            "account_type": "current",
            "beneficiary_reference": "SAMPLE-BEN-TEST",
        }
        if details is not None:
            payload["details"] = details
        response = self.api.post(
            f"/api/v1/finance/demo-disbursements/{case.pk}/beneficiary/",
            payload,
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertNotIn("SAMPLE000012345678", response.content.decode())
        beneficiary_id = response.json()["beneficiary"]["id"]
        verified = self.api.post(
            f"/api/v1/finance/demo-beneficiaries/{beneficiary_id}/verify/",
            {},
            format="json",
        )
        self.assertEqual(verified.status_code, 200, verified.content)
        self.assertEqual(verified.json()["verification_result"], "DEMO VERIFIED")
        return DemoDisbursementBeneficiary.objects.get(pk=beneficiary_id)

    def test_finance_verification_sends_case_to_branch_manager(self):
        case = self.create_case()
        case.status = "finance_review"
        case.finance_verified_by = ""
        case.finance_verified_at = None
        case.checklist = {}
        case.save(
            update_fields=[
                "status",
                "finance_verified_by",
                "finance_verified_at",
                "checklist",
                "updated_at",
            ]
        )
        checklist = {
            key: True
            for key in (
                "sanction_verified",
                "rate_emi_verified",
                "charges_verified",
                "down_payment_confirmed",
                "documents_verified",
                "beneficiary_verified",
            )
        }

        response = self.api.post(
            "/api/v1/finance/disbursements/ready/",
            {
                "application_reference": case.application_reference,
                "checklist": checklist,
                "beneficiary_reference": "hdfcbank-002",
                "remarks": "approved",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.content)
        case.refresh_from_db()
        self.assertEqual(case.status, "ready_for_branch")
        self.assertEqual(case.beneficiary_reference, "hdfcbank-002")
        self.assertEqual(case.checklist["finance"], checklist)

    def test_finance_verification_creates_case_for_accepted_sanction(self):
        case = self.create_case()
        application = case.application
        case.approvals.all().delete()
        case.delete()
        checklist = {
            key: True
            for key in (
                "sanction_verified",
                "rate_emi_verified",
                "charges_verified",
                "down_payment_confirmed",
                "documents_verified",
                "beneficiary_verified",
            )
        }

        response = self.api.post(
            "/api/v1/finance/disbursements/ready/",
            {
                "application_reference": application.application_number,
                "checklist": checklist,
                "beneficiary_reference": "hdfcbank-002",
                "remarks": "approved",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.content)
        case = LoanDisbursement.objects.get(
            application_reference=application.application_number
        )
        self.assertEqual(case.status, "ready_for_branch")
        self.assertEqual(case.finance_verified_by, self.finance_id)
        self.assertEqual(case.beneficiary_reference, "hdfcbank-002")
        self.assertEqual(case.checklist["finance"], checklist)

    def test_branch_approval_locks_only_the_disbursement_case(self):
        case = self.create_case()
        case.approvals.all().delete()
        case.status = "ready_for_branch"
        case.approved_by = ""
        case.approved_at = None
        case.approval_reference = ""
        case.checklist = {"finance": case.checklist["finance"]}
        case.save(
            update_fields=[
                "status",
                "approved_by",
                "approved_at",
                "approval_reference",
                "checklist",
                "updated_at",
            ]
        )
        self.switch_role("Administrator")
        checklist = {
            key: True
            for key in (
                "credit_approval",
                "finance_verification",
                "sanction_amount",
                "kyc_verified",
                "documents_executed",
                "contribution_confirmed",
                "vehicle_dealer_verified",
                "dealer_bank_verified",
                "insurance_vehicle_docs",
                "conditions_clear",
                "beneficiary_amount_match",
            )
        }

        response = self.api.post(
            f"/api/v1/branch/disbursements/cases/{case.pk}/approve/",
            {
                "amount": str(case.approved_amount),
                "checklist": checklist,
                "remarks": "approved",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.content)
        case.refresh_from_db()
        self.assertEqual(case.status, "approved")
        self.assertEqual(case.checklist["branch"], checklist)

    def test_processing_case_saves_editable_demo_snapshot_without_changing_loan_records(self):
        case = self.create_case()
        case.status = "processing"
        case.save(update_fields=["status", "updated_at"])
        original_application_reference = case.application.application_number
        original_customer_name = self.workspace.data["profiles"][0]["name"]
        details = {
            "application_reference": "EDITED-DEMO-REF-01",
            "customer_name": "Demo Snapshot Customer",
            "dealer_name": "Demo Snapshot Dealer",
            "vehicle_model": "Demo Snapshot Vehicle",
            "final_sanctioned_amount": "850000.00",
            "interest_rate": "8.75",
            "tenure_months": 48,
            "payment_purpose": "Demo vehicle purchase",
        }

        self.beneficiary(case, details)

        case.refresh_from_db()
        case.application.refresh_from_db()
        response = self.api.get(
            f"/api/v1/finance/demo-disbursements/{case.pk}/"
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(case.demo_details_snapshot, details)
        self.assertEqual(
            response.json()["application_reference"], "EDITED-DEMO-REF-01"
        )
        self.assertEqual(
            response.json()["final_sanctioned_amount"], "850000.00"
        )
        self.assertEqual(case.application.application_number, original_application_reference)
        self.assertEqual(case.application.status, "accepted")
        self.assertEqual(case.application.owner, "customer-demo")
        self.assertEqual(self.workspace.data["profiles"][0]["name"], original_customer_name)

    def test_editable_demo_sanction_cannot_exceed_approved_limit(self):
        case = self.create_case()
        response = self.api.post(
            f"/api/v1/finance/demo-disbursements/{case.pk}/beneficiary/",
            {
                "account_holder_name": "SAMPLE VARUN MOTORS",
                "bank_name": "SAMPLE DEMO BANK",
                "bank_branch": "SAMPLE DIGITAL BRANCH",
                "account_number": "SAMPLE000012345678",
                "confirm_account_number": "SAMPLE000012345678",
                "ifsc_code": "DEMO0000001",
                "account_type": "current",
                "beneficiary_reference": "SAMPLE-BEN-OVER-LIMIT",
                "details": {"final_sanctioned_amount": "900000.01"},
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400, response.content)
        case.refresh_from_db()
        self.assertEqual(case.demo_details_snapshot, {})
        self.assertFalse(case.demo_beneficiaries.exists())

    def test_dealer_bank_details_can_be_saved_without_dealer_record(self):
        case = self.create_case()
        case.application.dealer = None
        case.application.vehicle.dealer = None
        case.application.vehicle.save(update_fields=["dealer"])
        case.application.save(update_fields=["dealer", "updated_at"])

        with TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            response = self.api.post(
                f"/api/v1/finance/dealer-disbursements/{case.pk}/bank-details/",
                {
                    "dealer_name": "Independent Dealer Motors",
                    "dealer_id": "MANUAL-001",
                    "contact_person": "Edited Contact",
                    "mobile": "9876543210",
                    "email": "dealer@example.com",
                    "address": "Edited Dealer Address",
                    "gstin": "27ABCDE1234F1Z5",
                    "customer_name": "Edited Customer Snapshot",
                    "loan_application_id": "DISPLAY-APP-001",
                    "vehicle_make": "Edited Make",
                    "vehicle_model": "Edited Model",
                    "vehicle_registration": "EDIT-1234",
                    "approved_loan_amount": "700000.00",
                    "customer_down_payment": "250000.00",
                    "processing_fee": "1000.00",
                    "other_charges": "500.00",
                    "final_disbursement_amount": "650000.00",
                    "account_holder_name": "Independent Dealer Motors",
                    "bank_name": "Example Bank",
                    "branch_name": "Central Branch",
                    "account_number": "123456789012",
                    "confirm_account_number": "123456789012",
                    "ifsc_code": "HDFC0001234",
                    "account_type": "current",
                    "bank_branch_address": "Main Street",
                    "dealer_invoice_number": "INV-001",
                    "dealer_invoice_amount": "900000.00",
                    "payment_remarks": "Approved invoice",
                    "disbursement_reference": "REF-001",
                    "bank_proof": SimpleUploadedFile(
                        "cancelled-cheque.pdf", b"%PDF-1.4 test", content_type="application/pdf"
                    ),
                },
                format="multipart",
            )

        self.assertEqual(response.status_code, 200, response.content)
        bank = DealerBankAccount.objects.get(workspace=self.workspace)
        disbursement = DealerDisbursement.objects.get(workspace=self.workspace)
        self.assertIsNone(bank.dealer)
        self.assertIsNone(disbursement.dealer)
        self.assertEqual(disbursement.dealer_name, "Independent Dealer Motors")
        self.assertEqual(disbursement.details_snapshot["customer_name"], "Edited Customer Snapshot")
        self.assertEqual(disbursement.details_snapshot["loan_application_id"], "DISPLAY-APP-001")
        self.assertEqual(bank.verification_status, "pending")
        self.assertEqual(case.application.application_number, case.application_reference)
        self.assertEqual(response.json()["bank"]["masked_account_number"], "XXXX XXXX 9012")
        verified = self.api.post(
            f"/api/v1/finance/dealer-disbursements/{case.pk}/bank-details/verify/",
            {"confirmation": True},
            format="json",
        )
        self.assertEqual(verified.status_code, 200, verified.content)
        bank.refresh_from_db()
        self.assertEqual(bank.verification_status, "verified")
        details = self.api.get(
            f"/api/v1/finance/dealer-disbursements/{case.pk}/"
        )
        self.assertEqual(details.status_code, 200, details.content)
        self.assertEqual(details.json()["dealer"]["name"], "Independent Dealer Motors")
        self.assertEqual(details.json()["payment"]["customer_name"], "Edited Customer Snapshot")
        self.assertEqual(details.json()["payment"]["approved_loan_amount"], "700000.00")
        history = self.api.get("/api/v1/finance/dealer-disbursements/history/")
        self.assertEqual(history.status_code, 200, history.content)
        self.assertEqual(history.json()["results"][0]["dealer_name"], "Independent Dealer Motors")
        with patch(
            "lending.rest.dealer_disbursements.urlopen",
            side_effect=AssertionError("Demo payouts must not call a payment provider."),
        ):
            payment = self.api.post(
                f"/api/v1/finance/dealer-disbursements/{case.pk}/confirm/",
                {"confirmation": True},
                format="json",
            )
        self.assertEqual(payment.status_code, 200, payment.content)
        self.assertTrue(payment.json()["demo_mode"])
        self.assertEqual(payment.json()["status"], "PROCESSING")
        self.assertIn("no real bank transfer", payment.json()["message"])
        disbursement.refresh_from_db()
        self.assertEqual(disbursement.payment_provider, "DEMO")

    def test_signed_razorpayx_payout_webhook_updates_disbursement_once(self):
        case = self.create_case()
        bank = DealerBankAccount.objects.create(
            workspace=self.workspace,
            account_holder_name="Independent Dealer Motors",
            bank_name="Example Bank",
            branch_name="Central Branch",
            account_number_encrypted=encrypt_account("123456789012"),
            account_number_last_four="9012",
            account_fingerprint="test-fingerprint",
            ifsc_code="HDFC0001234",
            account_type="current",
            created_by=self.finance_id,
        )
        disbursement = DealerDisbursement.objects.create(
            workspace=self.workspace,
            loan_application=case.application,
            loan_application_reference=case.application_reference,
            dealer_bank_account=bank,
            invoice_number="INV-WEBHOOK-001",
            dealer_invoice_amount=Decimal("900000.00"),
            approved_amount=Decimal("900000.00"),
            disbursement_amount=Decimal("650000.00"),
            payment_provider="RAZORPAYX_TEST",
            provider_transaction_id="pout_test123",
            idempotency_key="dealer-webhook-test-001",
            payment_status="PROCESSING",
            initiated_by=self.finance_id,
        )
        event = {
            "event": "payout.failed",
            "payload": {
                "payout": {
                    "entity": {
                        "id": "pout_test123",
                        "amount": 65000000,
                        "currency": "INR",
                        "reference_id": disbursement.idempotency_key,
                        "status": "failed",
                    }
                }
            },
        }
        raw = json.dumps(event)
        secret = "razorpayx-webhook-secret"
        signature = hmac.new(
            secret.encode(), raw.encode(), hashlib.sha256
        ).hexdigest()

        with patch.dict(
            os.environ,
            {
                "RAZORPAYX_WEBHOOK_SECRET": secret,
                "RAZORPAY_WEBHOOK_SECRET": "different-checkout-secret",
            },
            clear=True,
        ):
            response = self.api.post(
                "/api/payments/webhook",
                data=raw,
                content_type="application/json",
                HTTP_X_RAZORPAY_SIGNATURE=signature,
            )
            replay = self.api.post(
                "/api/payments/webhook",
                data=raw,
                content_type="application/json",
                HTTP_X_RAZORPAY_SIGNATURE=signature,
            )

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(replay.status_code, 200, replay.content)
        disbursement.refresh_from_db()
        case.refresh_from_db()
        self.assertEqual(disbursement.payment_status, "FAILED")
        self.assertEqual(case.status, "failed")
        self.assertEqual(
            DisbursementTransaction.objects.filter(case=case).count(), 1
        )
        self.assertEqual(
            DisbursementHistory.objects.filter(
                case=case, action="razorpayx_payout_failed"
            ).count(),
            1,
        )
        self.assertEqual(
            RazorpayWebhookEvent.objects.filter(
                event_name="payout.failed",
                processing_status="processed",
            ).count(),
            1,
        )

    def payment_payload(self, key, amount="900000", payment_type="full"):
        return {
            "idempotency_key": key,
            "amount": amount,
            "payment_type": payment_type,
            "confirmation": True,
            "remarks": "Confirmed sample demo payment.",
        }

    def test_real_bank_account_numbers_are_rejected(self):
        case = self.create_case()
        response = self.api.post(
            f"/api/v1/finance/demo-disbursements/{case.pk}/beneficiary/",
            {
                "account_holder_name": "SAMPLE VARUN MOTORS",
                "bank_name": "SAMPLE DEMO BANK",
                "bank_branch": "SAMPLE DIGITAL BRANCH",
                "account_number": "123456789012",
                "confirm_account_number": "123456789012",
                "ifsc_code": "DEMO0000001",
                "account_type": "current",
                "beneficiary_reference": "SAMPLE-BEN-TEST",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400, response.content)
        self.assertFalse(DemoDisbursementBeneficiary.objects.filter(case=case).exists())

    def test_branch_approved_legacy_failure_is_visible_for_safe_demo_retry(self):
        case = self.create_case()
        case.status = "failed"
        case.save(update_fields=["status"])
        DisbursementTransaction.objects.create(
            case=case,
            idempotency_key="prior-failed-provider-attempt",
            amount=case.approved_amount,
            status="failed",
            is_sandbox=True,
            created_by=self.finance_id,
        )
        self.beneficiary(case)

        queue = self.api.get("/api/v1/finance/demo-disbursements/")
        self.assertEqual(queue.status_code, 200, queue.content)
        self.assertIn(case.pk, {item["id"] for item in queue.json()["results"]})

        response = self.api.post(
            f"/api/v1/finance/demo-disbursements/{case.pk}/execute/",
            self.payment_payload("test-safe-retry-idempotency-0001"),
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["payment"]["status"], "successful")
        case.refresh_from_db()
        self.assertEqual(case.status, "demo_disbursed")

    def test_failed_cases_with_processing_or_successful_provider_attempt_are_hidden(self):
        cases = []
        for status in ("processing", "succeeded"):
            case = self.create_case()
            case.status = "failed"
            case.save(update_fields=["status"])
            DisbursementTransaction.objects.create(
                case=case,
                idempotency_key=f"provider-attempt-{status}",
                amount=case.approved_amount,
                status=status,
                created_by=self.finance_id,
            )
            cases.append(case)

        queue = self.api.get("/api/v1/finance/demo-disbursements/")
        self.assertEqual(queue.status_code, 200, queue.content)
        visible_ids = {item["id"] for item in queue.json()["results"]}
        for case in cases:
            self.assertNotIn(case.pk, visible_ids)

    def test_success_is_idempotent_and_isolated_from_production_lms_and_ledger(self):
        case = self.create_case()
        beneficiary = self.beneficiary(case)
        response = self.api.post(
            f"/api/v1/finance/demo-disbursements/{case.pk}/execute/",
            self.payment_payload("test-success-idempotency-0001"),
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        payment_data = response.json()["payment"]
        self.assertEqual(payment_data["status"], "successful")
        self.assertTrue(payment_data["transaction_reference"].startswith("DEMO-DISB-"))
        self.assertEqual(payment_data["payment_mode"], "NEFT")
        self.assertEqual(payment_data["transaction_charges"], "25.00")
        self.assertEqual(payment_data["total_debit"], "900025.00")
        self.assertTrue(payment_data["simulated_utr_reference"].startswith("DEMO-UTR-"))
        self.assertEqual(payment_data["masked_account_number"], "**** 5678")
        self.assertNotIn("SAMPLE000012345678", response.content.decode())
        payment = DemoDisbursementPayment.objects.get(pk=payment_data["id"])
        self.assertFalse(payment.response_details["funds_transferred"])
        self.assertEqual(DemoDisbursementReceipt.objects.filter(payment=payment).count(), 1)
        self.assertEqual(DemoFinanceLedgerEntry.objects.filter(payment=payment).count(), 2)
        bank_ledger = DemoBankLedger.objects.get(payment=payment)
        self.assertEqual(bank_ledger.amount, Decimal("900025.00"))
        self.assertEqual(bank_ledger.balance_after, Decimal("49099975.00"))
        self.assertEqual(beneficiary.payments.get().pk, payment.pk)
        case.refresh_from_db()
        self.assertEqual(case.status, "demo_disbursed")
        case.application.refresh_from_db()
        self.assertEqual(case.application.status, "demo_disbursed")
        self.assertFalse(AutoLoanAccount.objects.filter(application=case.application).exists())
        self.assertFalse(AutoDisbursement.objects.filter(application=case.application).exists())
        self.assertFalse(DemoLoanAccount.objects.filter(application=case.application).exists())

        repeated = self.api.post(
            f"/api/v1/finance/demo-disbursements/{case.pk}/execute/",
            self.payment_payload("test-success-idempotency-0001"),
            format="json",
        )
        self.assertEqual(repeated.status_code, 200, repeated.content)
        self.assertEqual(repeated.json()["payment"]["id"], payment.pk)
        self.assertEqual(DemoDisbursementPayment.objects.filter(case=case).count(), 1)

        receipt = self.api.get(
            f"/api/v1/finance/demo-payments/{payment.pk}/receipt/"
        )
        self.assertEqual(receipt.status_code, 200)
        self.assertEqual(receipt["Content-Type"], "application/pdf")
        self.assertTrue(b"".join(receipt.streaming_content).startswith(b"%PDF-"))

    def test_rtgs_minimum_is_enforced_and_charges_are_part_of_demo_debit(self):
        case = self.create_case()
        self.beneficiary(case)
        invalid = self.api.post(
            f"/api/v1/finance/demo-disbursements/{case.pk}/execute/",
            {
                **self.payment_payload("test-rtgs-below-minimum-0001", "199999", "partial"),
                "payment_mode": "RTGS",
            },
            format="json",
        )
        self.assertEqual(invalid.status_code, 400, invalid.content)
        self.assertFalse(DemoDisbursementPayment.objects.filter(case=case).exists())
        self.assertFalse(DemoBankLedger.objects.exists())

        valid = self.api.post(
            f"/api/v1/finance/demo-disbursements/{case.pk}/execute/",
            {
                **self.payment_payload("test-rtgs-valid-payment-0001"),
                "payment_mode": "RTGS",
            },
            format="json",
        )
        self.assertEqual(valid.status_code, 201, valid.content)
        payment = DemoDisbursementPayment.objects.get(pk=valid.json()["payment"]["id"])
        self.assertEqual(payment.payment_mode, "RTGS")
        self.assertEqual(payment.transaction_charges, Decimal("50.00"))
        self.assertEqual(payment.total_debit, Decimal("900050.00"))
        self.assertEqual(DemoBankLedger.objects.get(payment=payment).amount, Decimal("900050.00"))

    def test_insufficient_demo_central_balance_rejects_payment_without_debit(self):
        case = self.create_case()
        self.beneficiary(case)
        account_response = self.api.get("/api/v1/finance/demo-central-accounts/")
        self.assertEqual(account_response.status_code, 200, account_response.content)
        account = DemoCentralBankAccount.objects.get(
            pk=account_response.json()["results"][0]["id"]
        )
        account.opening_demo_balance = Decimal("100.00")
        account.save(update_fields=["opening_demo_balance", "updated_at"])

        response = self.api.post(
            f"/api/v1/finance/demo-disbursements/{case.pk}/execute/",
            self.payment_payload("test-central-insufficient-0001"),
            format="json",
        )
        self.assertEqual(response.status_code, 409, response.content)
        self.assertFalse(DemoDisbursementPayment.objects.filter(case=case).exists())
        self.assertFalse(DemoBankLedger.objects.exists())

    def test_regular_workspace_demo_payment_does_not_update_real_disbursement_state(self):
        case = self.create_case()
        self.beneficiary(case)
        self.workspace.demo = False
        self.workspace.save(update_fields=["demo"])

        response = self.api.post(
            f"/api/v1/finance/demo-disbursements/{case.pk}/execute/",
            self.payment_payload("test-private-workspace-demo-0001"),
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["payment"]["status"], "successful")
        self.assertTrue(response.json()["payment"]["demo_only"])
        self.assertEqual(DemoBankLedger.objects.count(), 1)

        case.refresh_from_db()
        case.application.refresh_from_db()
        self.assertEqual(case.status, "approved")
        self.assertEqual(case.application.status, "accepted")
        self.assertFalse(DemoLoanAccount.objects.filter(application=case.application).exists())
        queue = self.api.get("/api/v1/finance/demo-disbursements/")
        self.assertEqual(queue.status_code, 200, queue.content)
        self.assertNotIn(case.pk, {row["id"] for row in queue.json()["results"]})

    def test_processing_case_opens_demo_flow_without_touching_provider_transaction(self):
        case = self.create_case()
        self.beneficiary(case)
        self.workspace.demo = False
        self.workspace.save(update_fields=["demo"])
        case.status = "processing"
        case.save(update_fields=["status", "updated_at"])
        provider_attempt = DisbursementTransaction.objects.create(
            case=case,
            idempotency_key="existing-provider-processing-attempt",
            amount=case.approved_amount,
            status="processing",
            provider_reference="prior-provider-pending",
            created_by=self.finance_id,
        )

        details = self.api.get(
            f"/api/v1/finance/demo-disbursements/{case.pk}/"
        )
        self.assertEqual(details.status_code, 200, details.content)
        self.assertEqual(details.json()["case_status"], "processing")

        payment = self.api.post(
            f"/api/v1/finance/demo-disbursements/{case.pk}/execute/",
            self.payment_payload("test-processing-case-demo-0001"),
            format="json",
        )
        self.assertEqual(payment.status_code, 201, payment.content)
        self.assertEqual(payment.json()["payment"]["status"], "successful")
        case.refresh_from_db()
        provider_attempt.refresh_from_db()
        self.assertEqual(case.status, "processing")
        self.assertEqual(provider_attempt.status, "processing")
        self.assertEqual(provider_attempt.provider_reference, "prior-provider-pending")

    def test_maker_checker_requires_a_different_finance_manager(self):
        case = self.create_case()
        self.beneficiary(case)
        account = self.api.get("/api/v1/finance/demo-central-accounts/").json()["results"][0]
        source = DemoCentralBankAccount.objects.get(pk=account["id"])
        source.maker_checker_enabled = True
        source.save(update_fields=["maker_checker_enabled", "updated_at"])

        created = self.api.post(
            f"/api/v1/finance/demo-disbursements/{case.pk}/execute/",
            self.payment_payload("test-maker-checker-payment-0001"),
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.content)
        payment_data = created.json()["payment"]
        self.assertEqual(payment_data["status"], "awaiting_approval")
        payment = DemoDisbursementPayment.objects.get(pk=payment_data["id"])
        self.assertFalse(DemoBankLedger.objects.filter(payment=payment).exists())
        self.assertEqual(
            self.api.post(
                f"/api/v1/finance/demo-payments/{payment.pk}/approve/",
                {},
                format="json",
            ).status_code,
            403,
        )

        self.workspace.refresh_from_db()
        checker = deepcopy(
            next(
                profile
                for profile in self.workspace.data["profiles"]
                if profile["role"] == "Finance Manager"
            )
        )
        checker["id"] = "demo-finance-checker-2"
        checker["name"] = "Demo Finance Checker"
        self.workspace.data["profiles"].insert(0, checker)
        self.workspace.save(update_fields=["data"])
        self.switch_role("Finance Manager")
        approved = self.api.post(
            f"/api/v1/finance/demo-payments/{payment.pk}/approve/",
            {"remarks": "Checker approval from another Finance Manager."},
            format="json",
        )
        self.assertEqual(approved.status_code, 200, approved.content)
        self.assertEqual(approved.json()["payment"]["status"], "successful")
        payment.refresh_from_db()
        self.assertNotEqual(payment.authorized_by, payment.processed_by)
        self.assertEqual(DemoBankLedger.objects.filter(payment=payment).count(), 1)

    def test_only_demo_administrator_can_configure_central_account(self):
        account = self.api.get("/api/v1/finance/demo-central-accounts/").json()["results"][0]
        rejected = self.api.post(
            "/api/v1/finance/demo-central-accounts/",
            {"id": account["id"], "maker_checker_enabled": True},
            format="json",
        )
        self.assertEqual(rejected.status_code, 403, rejected.content)

        self.switch_role("Administrator")
        configured = self.api.post(
            "/api/v1/finance/demo-central-accounts/",
            {
                "id": account["id"],
                "account_reference": account["account_reference"],
                "account_holder_name": account["account_holder_name"],
                "bank_name": account["bank_name"],
                "branch_name": account["branch_name"],
                "ifsc_code": account["ifsc_code"],
                "opening_demo_balance": account["opening_demo_balance"],
                "neft_charge": account["neft_charge"],
                "rtgs_charge": account["rtgs_charge"],
                "rtgs_minimum": account["rtgs_minimum"],
                "maker_checker_enabled": True,
                "is_active": True,
            },
            format="json",
        )
        self.assertEqual(configured.status_code, 200, configured.content)
        account_obj = DemoCentralBankAccount.objects.get(pk=account["id"])
        self.assertTrue(account_obj.maker_checker_enabled)

    def test_failed_demo_payment_can_be_retried_as_a_new_attempt(self):
        case = self.create_case()
        self.beneficiary(case)
        with override_settings(DEMO_PAYMENT_OUTCOME="FAILED"):
            failed = self.api.post(
                f"/api/v1/finance/demo-disbursements/{case.pk}/execute/",
                self.payment_payload("test-failure-idempotency-0001"),
                format="json",
            )
        self.assertEqual(failed.status_code, 201, failed.content)
        failed_payment = failed.json()["payment"]
        self.assertEqual(failed_payment["status"], "failed")
        self.assertFalse(DemoFinanceLedgerEntry.objects.exists())
        self.assertEqual(DemoDisbursementReceipt.objects.count(), 0)

        with override_settings(DEMO_PAYMENT_OUTCOME="SUCCESS"):
            retried = self.api.post(
                f"/api/v1/finance/demo-payments/{failed_payment['id']}/retry/",
                self.payment_payload("test-retry-idempotency-0002"),
                format="json",
            )
        self.assertEqual(retried.status_code, 201, retried.content)
        self.assertEqual(retried.json()["payment"]["status"], "successful")
        self.assertEqual(DemoDisbursementPayment.objects.filter(case=case).count(), 2)
        self.assertEqual(DemoDisbursementPayment.objects.get(pk=failed_payment["id"]).status, "failed")
        case.refresh_from_db()
        self.assertEqual(case.status, "demo_disbursed")

    def test_pending_payment_requires_status_refresh_before_completion(self):
        case = self.create_case()
        self.beneficiary(case)
        with override_settings(DEMO_PAYMENT_OUTCOME="PENDING"):
            pending = self.api.post(
                f"/api/v1/finance/demo-disbursements/{case.pk}/execute/",
                self.payment_payload("test-pending-idempotency-0001"),
                format="json",
            )
        self.assertEqual(pending.status_code, 201, pending.content)
        payment_data = pending.json()["payment"]
        self.assertEqual(payment_data["status"], "pending")
        case.refresh_from_db()
        self.assertEqual(case.status, "demo_processing")
        self.assertEqual(case.application.status, "accepted")
        self.assertFalse(DemoDisbursementReceipt.objects.exists())
        ready = self.api.get("/api/v1/finance/disbursements/ready/")
        self.assertEqual(ready.status_code, 200, ready.content)
        self.assertNotIn(
            case.application_reference,
            {
                row["application_reference"]
                for row in ready.json()["results"]
            },
        )

        with override_settings(DEMO_PAYMENT_REFRESH_OUTCOME="SUCCESS"):
            refreshed = self.api.post(
                f"/api/v1/finance/demo-payments/{payment_data['id']}/refresh/",
                {},
                format="json",
            )
        self.assertEqual(refreshed.status_code, 200, refreshed.content)
        self.assertEqual(refreshed.json()["payment"]["status"], "successful")
        case.application.refresh_from_db()
        self.assertEqual(case.application.status, "demo_disbursed")

    def test_partial_payment_can_be_followed_by_remaining_full_payment(self):
        case = self.create_case()
        self.beneficiary(case)
        partial = self.api.post(
            f"/api/v1/finance/demo-disbursements/{case.pk}/execute/",
            self.payment_payload(
                "test-partial-idempotency-0001",
                amount="300000",
                payment_type="partial",
            ),
            format="json",
        )
        self.assertEqual(partial.status_code, 201, partial.content)
        self.assertEqual(partial.json()["payment"]["status"], "successful")
        case.refresh_from_db()
        self.assertEqual(case.status, "approved")
        case.application.refresh_from_db()
        self.assertEqual(case.application.status, "accepted")

        remaining = self.api.post(
            f"/api/v1/finance/demo-disbursements/{case.pk}/execute/",
            self.payment_payload("test-remaining-idempotency-0002", amount="600000"),
            format="json",
        )
        self.assertEqual(remaining.status_code, 201, remaining.content)
        self.assertEqual(remaining.json()["payment"]["status"], "successful")
        self.assertEqual(
            DemoDisbursementPayment.objects.filter(case=case, status="successful").count(),
            2,
        )
        case.refresh_from_db()
        self.assertEqual(case.status, "demo_disbursed")

    def test_explicit_demo_lms_activation_uses_separate_models(self):
        case = self.create_case()
        self.beneficiary(case)
        with override_settings(DEMO_LMS_ENABLED=True):
            response = self.api.post(
                f"/api/v1/finance/demo-disbursements/{case.pk}/execute/",
                self.payment_payload("test-demo-lms-idempotency-0001"),
                format="json",
            )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(DemoLoanAccount.objects.filter(application=case.application).count(), 1)
        self.assertEqual(DemoLoanEMISchedule.objects.count(), 60)
        self.assertFalse(AutoLoanAccount.objects.filter(application=case.application).exists())
        self.assertFalse(AutoDisbursement.objects.filter(application=case.application).exists())

    def test_only_assigned_branch_approved_cases_are_visible(self):
        case = self.create_case(branch="Guntur")
        response = self.api.get(
            f"/api/v1/finance/demo-disbursements/{case.pk}/"
        )
        self.assertEqual(response.status_code, 404, response.content)

        branch_manager = self.api.post(
            "/api/v1/workspace/role/",
            {"role": "Branch Manager"},
            format="json",
        )
        self.assertEqual(branch_manager.status_code, 200, branch_manager.content)
        self.api.credentials(
            HTTP_AUTHORIZATION="Bearer " + branch_manager.json()["access"]
        )
        denied = self.api.get("/api/v1/finance/demo-disbursements/")
        self.assertEqual(denied.status_code, 403, denied.content)

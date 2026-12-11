from datetime import timedelta
from decimal import Decimal

from django.core.cache import cache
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
    DemoDisbursementBeneficiary,
    DemoDisbursementPayment,
    DemoDisbursementReceipt,
    DemoFinanceLedgerEntry,
    DemoLoanAccount,
    DemoLoanEMISchedule,
    DisbursementApproval,
    DisbursementTransaction,
    LoanDisbursement,
    Workspace,
)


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

    def beneficiary(self, case):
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
                "beneficiary_reference": "SAMPLE-BEN-TEST",
            },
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
        self.assertEqual(payment_data["payment_mode"], "DEMO / SANDBOX")
        self.assertEqual(payment_data["masked_account_number"], "**** 5678")
        self.assertNotIn("SAMPLE000012345678", response.content.decode())
        payment = DemoDisbursementPayment.objects.get(pk=payment_data["id"])
        self.assertFalse(payment.response_details["funds_transferred"])
        self.assertEqual(DemoDisbursementReceipt.objects.filter(payment=payment).count(), 1)
        self.assertEqual(DemoFinanceLedgerEntry.objects.filter(payment=payment).count(), 2)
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

import hashlib
import hmac
import json
import os
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from . import access, domain
from .authentication import create_credentials
from .models import (
    AutoEMISchedule,
    AutoLoanAccount,
    AutoLoanApplication,
    AutoLoanProduct,
    AutoPayment,
    AutoPaymentAllocation,
    AutoVehicle,
    CustomerEmailNotification,
    Workspace,
)


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    EMAIL_HOST="mail.example.test",
    EMAIL_HOST_USER="smtp-test-user",
    EMAIL_HOST_PASSWORD="smtp-test-password",
    SMTP_FROM="POTLA Finance <no-reply@example.test>",
)
class CustomerEMIPaymentTests(TestCase):
    def setUp(self):
        cache.clear()
        mail.outbox.clear()
        self.api = APIClient()
        self.api.get("/")
        self.csrf = self.api.cookies["csrftoken"].value
        self.workspace = Workspace.objects.create(
            demo=False, data=domain.fixture(False)
        )
        access.ensure(self.workspace.data, False)
        self.customer = domain.profile(
            "customer-emi-checkout",
            "EMI Customer",
            "customer-emi-checkout@example.test",
        )
        self.workspace.data.setdefault("profiles", []).append(self.customer)
        self.workspace.save(update_fields=["data"])
        create_credentials(
            self.workspace, self.customer, "CustomerEMITestPassword2026"
        )
        login = self.api.post(
            "/api/v1/auth/login/",
            {
                "email": self.customer["email"],
                "password": "CustomerEMITestPassword2026",
                "role": "customer",
            },
            format="json",
            HTTP_X_CSRFTOKEN=self.csrf,
        )
        self.assertEqual(login.status_code, 200, login.content)
        self.api.credentials(
            HTTP_AUTHORIZATION="Bearer " + login.json()["access"]
        )

        product = AutoLoanProduct.objects.create(
            workspace=self.workspace,
            code="CUSTOMER-EMI-TEST",
            name="Customer EMI Test Loan",
            product_type="new_car",
            minimum_amount=100000,
            maximum_amount=2000000,
            interest_rate=9,
            interest_type="fixed",
            minimum_tenure_months=12,
            maximum_tenure_months=84,
        )
        vehicle = AutoVehicle.objects.create(
            workspace=self.workspace,
            owner=self.customer["id"],
            category="new_car",
            manufacturer="Sample",
            model="EMI Test",
            manufacturing_year=2025,
            condition="new",
            fuel_type="petrol",
            on_road_price=Decimal("1250000"),
            invoice_value=Decimal("1200000"),
        )
        application = AutoLoanApplication.objects.create(
            workspace=self.workspace,
            product=product,
            vehicle=vehicle,
            owner=self.customer["id"],
            branch="Hyderabad",
            employment_type="salaried",
            monthly_net_income=Decimal("90000"),
            requested_amount=Decimal("900000"),
            requested_tenure_months=60,
            down_payment=Decimal("350000"),
            status="disbursed",
        )
        self.account = AutoLoanAccount.objects.create(
            workspace=self.workspace,
            application=application,
            principal=Decimal("900000"),
            outstanding_principal=Decimal("850000"),
            interest_rate=Decimal("9"),
            tenure_months=60,
            disbursed_on=timezone.localdate() - timedelta(days=30),
            first_emi_date=timezone.localdate(),
            maturity_date=timezone.localdate() + timedelta(days=365),
        )
        self.installment = AutoEMISchedule.objects.create(
            account=self.account,
            installment_number=1,
            due_date=timezone.localdate(),
            opening_balance=Decimal("850000"),
            emi_amount=Decimal("15000"),
            principal_component=Decimal("12000"),
            interest_component=Decimal("3000"),
            closing_balance=Decimal("838000"),
        )
        self.provider_secret = "customer-emi-test-provider-secret"
        self.webhook_secret = "customer-emi-test-webhook-secret"
        self.environment = patch.dict(
            os.environ,
            {
                "RAZORPAY_MODE": "test",
                "RAZORPAY_KEY_ID": "rzp_test_customer_emi",
                "RAZORPAY_KEY_SECRET": self.provider_secret,
                "RAZORPAY_WEBHOOK_SECRET": self.webhook_secret,
            },
        )
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.provider_calls = []
        self.payment_entity = {}
        self.provider = patch(
            "lending.rest.customer_emi.provider",
            side_effect=self.provider_response,
        )
        self.provider_mock = self.provider.start()
        self.addCleanup(self.provider.stop)

    def provider_response(self, path, body=None):
        self.provider_calls.append((path, body))
        if path == "orders":
            return {
                "id": "order_CustomerEMI001",
                "amount": body["amount"],
                "currency": "INR",
                "status": "created",
            }
        if path == "payments/pay_CustomerEMI001":
            return self.payment_entity
        if path == "payments/pay_CustomerEMIFailed":
            return {
                "id": "pay_CustomerEMIFailed",
                "order_id": "order_CustomerEMI001",
                "status": "failed",
                "currency": "INR",
                "amount": 1500000,
                "method": "upi",
                "error_description": "Payment declined",
            }
        if path == "orders/order_CustomerEMI001":
            return {
                "id": "order_CustomerEMI001",
                "amount": 1500000,
                "amount_paid": 0,
                "currency": "INR",
                "status": "created",
            }
        raise AssertionError(f"Unexpected provider request: {path}")

    def create_order(self):
        return self.api.post(
            "/api/payments/emi/create-order/",
            {
                "account_number": self.account.account_number,
                "installment_number": self.installment.installment_number,
                "amount": 1,
                "idempotency_key": "customer-emi-order-001",
            },
            format="json",
        )

    def captured_entity(self, order_id):
        return {
            "id": "pay_CustomerEMI001",
            "order_id": order_id,
            "status": "captured",
            "captured": True,
            "currency": "INR",
            "amount": 1500000,
            "amount_refunded": 0,
            "method": "upi",
        }

    def test_create_order_uses_database_amount_and_reuses_pending_order(self):
        with patch("lending.rest.customer_emi.provider", side_effect=self.provider_response):
            first = self.create_order()
            retry = self.api.post(
                "/api/payments/emi/create-order/",
                {
                    "account_number": self.account.account_number,
                    "installment_number": self.installment.installment_number,
                    "idempotency_key": "customer-emi-order-retry",
                },
                format="json",
            )
        self.assertEqual(first.status_code, 201, first.content)
        self.assertEqual(retry.status_code, 200, retry.content)
        self.assertEqual(first.json()["amount"], 1500000)
        self.assertEqual(first.json()["order_id"], retry.json()["order_id"])
        self.assertNotIn(self.provider_secret, first.content.decode())
        self.assertEqual(AutoPayment.objects.filter(payment_type="regular").count(), 1)
        self.assertEqual(
            AutoPaymentAllocation.objects.get().allocation_status, "reserved"
        )

    def test_signature_verified_capture_updates_schedule_balance_and_receipt(self):
        order = self.create_order().json()
        self.payment_entity = self.captured_entity(order["order_id"])
        signature = hmac.new(
            self.provider_secret.encode(),
            f'{order["order_id"]}|{self.payment_entity["id"]}'.encode(),
            hashlib.sha256,
        ).hexdigest()
        with self.captureOnCommitCallbacks(execute=True):
            result = self.api.post(
                "/api/payments/emi/verify/",
                {
                    "razorpay_order_id": order["order_id"],
                    "razorpay_payment_id": self.payment_entity["id"],
                    "razorpay_signature": signature,
                },
                format="json",
            )
        self.assertEqual(result.status_code, 200, result.content)
        self.assertEqual(result.json()["status"], "SUCCESS")
        self.installment.refresh_from_db()
        self.account.refresh_from_db()
        self.assertEqual(self.installment.status, "paid")
        self.assertEqual(self.installment.paid_amount, Decimal("15000.00"))
        self.assertEqual(
            self.account.outstanding_principal, Decimal("838000.00")
        )
        history = self.api.get("/api/customer/payment-history/")
        self.assertEqual(history.status_code, 200, history.content)
        self.assertEqual(history.json()["results"][0]["status"], "SETTLED")
        receipt = self.api.get(
            f'/api/payments/emi/receipt/{result.json()["payment_id"]}/'
        )
        self.assertEqual(receipt.status_code, 200)
        self.assertEqual(receipt["Content-Type"], "application/pdf")
        self.assertIn(
            b"POTLA FINANCE SOLUTIONS",
            b"".join(receipt.streaming_content),
        )
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.customer["email"]])
        self.assertIn("EMI Payment Received", mail.outbox[0].subject)
        self.assertIn("EMI-00000001", mail.outbox[0].body)
        notification = CustomerEmailNotification.objects.get(
            event_key=f'emi-payment-{result.json()["payment_id"]}'
        )
        self.assertEqual(notification.status, "sent")

    def test_invalid_signature_and_foreign_account_cannot_pay(self):
        unauthenticated = APIClient().post(
            "/api/payments/emi/create-order/",
            {
                "account_number": self.account.account_number,
                "installment_number": self.installment.installment_number,
                "idempotency_key": "unauthenticated-emi",
            },
            format="json",
        )
        self.assertEqual(unauthenticated.status_code, 401)
        foreign = self.api.post(
            "/api/payments/emi/create-order/",
            {
                "account_number": "NOT-OWNED",
                "installment_number": self.installment.installment_number,
                "idempotency_key": "foreign-emi-order-001",
            },
            format="json",
        )
        self.assertEqual(foreign.status_code, 404)
        order = self.create_order().json()
        invalid = self.api.post(
            "/api/payments/emi/verify/",
            {
                "razorpay_order_id": order["order_id"],
                "razorpay_payment_id": "pay_CustomerEMI001",
                "razorpay_signature": "invalid",
            },
            format="json",
        )
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(self.provider_mock.call_count, 1)
        self.installment.refresh_from_db()
        self.assertEqual(self.installment.status, "due")

    def test_failed_attempt_is_provider_verified_and_emi_remains_retryable(self):
        order = self.create_order().json()
        result = self.api.post(
            "/api/payments/emi/failed/",
            {
                "razorpay_order_id": order["order_id"],
                "razorpay_payment_id": "pay_CustomerEMIFailed",
            },
            format="json",
        )
        self.assertEqual(result.status_code, 200, result.content)
        history = self.api.get("/api/customer/payment-history/")
        entry = history.json()["results"][0]
        self.assertEqual(entry["latest_attempt_status"], "FAILED")
        schedule = self.api.get("/api/customer/emi-schedule/")
        row = schedule.json()["results"][0]["schedule"][0]
        self.assertTrue(row["payable"])
        self.assertTrue(row["reserved"])
        self.assertEqual(row["status"], "Due")

    def test_signed_webhook_settles_if_customer_browser_never_verifies(self):
        order = self.create_order().json()
        entity = self.captured_entity(order["order_id"])
        raw = json.dumps(
            {
                "id": "evt_customer_emi_capture_001",
                "event": "payment.captured",
                "payload": {"payment": {"entity": entity}},
            }
        )
        signature = hmac.new(
            self.webhook_secret.encode(), raw.encode(), hashlib.sha256
        ).hexdigest()
        first = self.api.post(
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
        self.assertEqual(first.status_code, 200, first.content)
        self.assertEqual(replay.status_code, 200, replay.content)
        self.assertTrue(replay.json()["duplicate"])
        self.installment.refresh_from_db()
        self.assertEqual(self.installment.status, "paid")
        self.assertEqual(
            AutoPayment.objects.get(payment_type="regular").status, "settled"
        )

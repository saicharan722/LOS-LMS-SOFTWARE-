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
    AutoPaymentAttempt,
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
class AdvanceEMIPaymentTests(TestCase):
    def setUp(self):
        cache.clear()
        self.api = APIClient()
        self.api.get("/")
        self.csrf = self.api.cookies["csrftoken"].value
        self.workspace = Workspace.objects.create(
            demo=False, data=domain.fixture(False)
        )
        access.ensure(self.workspace.data, False)
        self.customer = domain.profile(
            "advance-emi-customer",
            "Advance EMI Customer",
            "advance-emi-customer@example.test",
        )
        self.workspace.data.setdefault("profiles", []).append(self.customer)
        self.workspace.save(update_fields=["data"])
        create_credentials(
            self.workspace, self.customer, "AdvanceEMITestPassword2026"
        )
        login = self.api.post(
            "/api/v1/auth/login/",
            {
                "email": self.customer["email"],
                "password": "AdvanceEMITestPassword2026",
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
            code="ADV-EMI-TEST",
            name="Advance EMI Test Loan",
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
            model="Advance Test",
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
            first_emi_date=timezone.localdate() + timedelta(days=10),
            maturity_date=timezone.localdate() + timedelta(days=365),
        )
        self.schedules = []
        for number in (5, 6, 7):
            self.schedules.append(
                AutoEMISchedule.objects.create(
                    account=self.account,
                    installment_number=number,
                    due_date=timezone.localdate() + timedelta(days=number * 30),
                    opening_balance=Decimal("900000"),
                    emi_amount=Decimal("15000"),
                    principal_component=Decimal("12000"),
                    interest_component=Decimal("3000"),
                    closing_balance=Decimal("888000"),
                )
            )
        self.webhook_secret = "advance-emi-test-webhook-secret"
        self.provider_secret = "advance-emi-test-provider-secret"
        self.environment = patch.dict(
            os.environ,
            {
                "RAZORPAY_MODE": "test",
                "RAZORPAY_KEY_ID": "rzp_test_advance_emi",
                "RAZORPAY_KEY_SECRET": self.provider_secret,
                "RAZORPAY_WEBHOOK_SECRET": self.webhook_secret,
            },
        )
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.order_calls = 0
        self.order = {
            "id": "order_AdvanceTest",
            "amount": 3000000,
            "amount_paid": 0,
            "currency": "INR",
            "status": "created",
        }
        self.capture = {
            "id": "pay_AdvanceTest",
            "order_id": self.order["id"],
            "status": "captured",
            "captured": True,
            "currency": "INR",
            "amount": self.order["amount"],
            "amount_refunded": 0,
            "method": "upi",
        }
        self.gateway = patch(
            "lending.rest.advance_emi.provider",
            side_effect=self.provider_response,
        )
        self.gateway_mock = self.gateway.start()
        self.addCleanup(self.gateway.stop)

    def provider_response(self, path, body=None):
        if path == "orders":
            self.order_calls += 1
            self.order = {
                "id": f"order_AdvanceTest{self.order_calls}",
                "amount": body["amount"],
                "amount_paid": 0,
                "currency": "INR",
                "status": "created",
            }
            self.capture["order_id"] = self.order["id"]
            self.capture["amount"] = body["amount"]
            return self.order
        if path == "payments/pay_AdvanceTest":
            return self.capture
        if path == "orders/" + self.order["id"]:
            return self.order
        raise AssertionError(f"Unexpected provider request: {path}")

    def initiate(self, numbers=(5, 6), key="advance-emi-idem-001"):
        return self.api.post(
            "/api/v1/advance-emi/initiate/",
            {
                "account_number": self.account.account_number,
                "installment_numbers": list(numbers),
                "idempotency_key": key,
            },
            format="json",
            HTTP_X_CSRFTOKEN=self.csrf,
        )

    def signed_webhook(self, event, entity):
        raw = json.dumps(
            {"event": event, "payload": {"payment": {"entity": entity}}}
            if event.startswith("payment.")
            else {"event": event, "payload": {"refund": {"entity": entity}}}
        )
        signature = hmac.new(
            self.webhook_secret.encode(), raw.encode(), hashlib.sha256
        ).hexdigest()
        return self.api.post(
            "/api/payments/webhook",
            data=raw,
            content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE=signature,
        )

    def test_schedule_calculation_uses_actual_future_installment_values(self):
        loans = self.api.get("/api/lms/advance-emi/eligible-loans/")
        self.assertEqual(loans.status_code, 200, loans.content)
        self.assertEqual(loans.json()["results"][0]["emi_amount"], "15000.00")

        result = self.api.post(
            "/api/v1/advance-emi/calculate/",
            {
                "account_number": self.account.account_number,
                "installment_numbers": [5, 6],
            },
            format="json",
        )
        self.assertEqual(result.status_code, 200, result.content)
        self.assertEqual(result.json()["emi_total"], "30000.00")
        self.assertEqual(result.json()["charges"], "0.00")
        self.assertEqual(result.json()["total_payable"], "30000.00")

    def test_customer_cannot_access_another_customers_schedule(self):
        other = domain.profile(
            "advance-emi-other",
            "Another Customer",
            "advance-emi-other@example.test",
        )
        self.workspace.data["profiles"].append(other)
        self.workspace.save(update_fields=["data"])
        create_credentials(
            self.workspace, other, "AnotherCustomerPassword2026"
        )
        client = APIClient()
        client.get("/")
        login = client.post(
            "/api/v1/auth/login/",
            {
                "email": other["email"],
                "password": "AnotherCustomerPassword2026",
                "role": "customer",
            },
            format="json",
            HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value,
        )
        self.assertEqual(login.status_code, 200, login.content)
        client.credentials(
            HTTP_AUTHORIZATION="Bearer " + login.json()["access"]
        )
        response = client.get(
            f"/api/v1/advance-emi/schedule/{self.account.account_number}/"
        )
        self.assertEqual(response.status_code, 404, response.content)

    def test_capture_is_verified_idempotent_and_does_not_reduce_principal(self):
        initiated = self.initiate()
        self.assertEqual(initiated.status_code, 201, initiated.content)
        payment = AutoPayment.objects.get(pk=initiated.json()["payment_id"])
        self.assertEqual(payment.status, "pending")
        self.assertEqual(payment.amount, Decimal("30000.00"))
        self.assertEqual(
            AutoPaymentAllocation.objects.filter(
                payment=payment, allocation_status="reserved"
            ).count(),
            2,
        )
        for schedule in self.schedules[:2]:
            schedule.refresh_from_db()
            self.assertEqual(schedule.paid_amount, Decimal("0.00"))
            self.assertEqual(schedule.status, "due")

        signature = hmac.new(
            self.provider_secret.encode(),
            f'{self.order["id"]}|{self.capture["id"]}'.encode(),
            hashlib.sha256,
        ).hexdigest()
        body = {
            "razorpay_order_id": self.order["id"],
            "razorpay_payment_id": self.capture["id"],
            "razorpay_signature": signature,
        }
        with self.captureOnCommitCallbacks(execute=True):
            confirmed = self.api.post(
                "/api/v1/advance-emi/confirm/",
                body,
                format="json",
                HTTP_X_CSRFTOKEN=self.csrf,
            )
            self.assertEqual(confirmed.status_code, 200, confirmed.content)
            replay = self.api.post(
                "/api/v1/advance-emi/confirm/",
                body,
                format="json",
                HTTP_X_CSRFTOKEN=self.csrf,
            )
        self.assertEqual(replay.status_code, 200, replay.content)

        payment.refresh_from_db()
        self.account.refresh_from_db()
        self.assertEqual(payment.status, "settled")
        self.assertTrue(payment.receipt_number)
        self.assertEqual(payment.provider_payment_id, self.capture["id"])
        self.assertEqual(self.account.outstanding_principal, Decimal("850000.00"))
        for schedule in self.schedules[:2]:
            schedule.refresh_from_db()
            self.assertEqual(schedule.paid_amount, schedule.emi_amount)
            self.assertEqual(schedule.status, "paid_advance")
            self.assertEqual(schedule.payment_type, "advance")
            self.assertIsNotNone(schedule.actual_payment_date)
        self.assertEqual(
            AutoPaymentAllocation.objects.filter(
                payment=payment, allocation_status="settled"
            ).count(),
            2,
        )
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.customer["email"]])
        self.assertIn("5, 6", mail.outbox[0].body)
        notification = CustomerEmailNotification.objects.get(
            event_key=f"emi-payment-{payment.pk}"
        )
        self.assertEqual(notification.status, "sent")

    def test_wrong_signature_and_failed_gateway_event_do_not_pay_schedule(self):
        initiated = self.initiate(numbers=(5,), key="advance-emi-idem-fail")
        self.assertEqual(initiated.status_code, 201, initiated.content)
        payment = AutoPayment.objects.get(pk=initiated.json()["payment_id"])

        invalid = self.api.post(
            "/api/v1/advance-emi/confirm/",
            {
                "razorpay_order_id": self.order["id"],
                "razorpay_payment_id": self.capture["id"],
                "razorpay_signature": "0" * 64,
            },
            format="json",
        )
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(payment.status, "pending")

        failed = {
            "id": "pay_AdvanceFailed",
            "order_id": self.order["id"],
            "status": "failed",
            "currency": "INR",
            "amount": 1500000,
        }
        response = self.signed_webhook("payment.failed", failed)
        self.assertEqual(response.status_code, 200, response.content)
        payment.refresh_from_db()
        self.assertEqual(payment.status, "pending")
        self.assertEqual(
            payment.allocations.get().allocation_status,
            "reserved",
        )
        self.assertEqual(
            AutoPaymentAttempt.objects.get(
                provider_payment_id="pay_AdvanceFailed"
            ).status,
            "failed",
        )
        self.schedules[0].refresh_from_db()
        self.assertEqual(self.schedules[0].status, "due")
        self.assertEqual(self.schedules[0].paid_amount, Decimal("0.00"))

    def test_idempotency_and_pending_reservation_prevent_duplicate_orders(self):
        first = self.initiate(numbers=(5,), key="advance-emi-idem-same")
        self.assertEqual(first.status_code, 201, first.content)
        duplicate = self.initiate(numbers=(5,), key="advance-emi-idem-same")
        self.assertEqual(duplicate.status_code, 200, duplicate.content)
        self.assertTrue(duplicate.json()["duplicate"])
        self.assertEqual(
            self.gateway_mock.call_count,
            1,
        )
        conflict = self.initiate(numbers=(5,), key="advance-emi-idem-other")
        self.assertEqual(conflict.status_code, 409, conflict.content)
        self.assertEqual(AutoPayment.objects.filter(payment_type="advance").count(), 1)

    def test_cancel_releases_reserved_installment_only_after_provider_check(self):
        initiated = self.initiate(numbers=(5,), key="advance-emi-idem-cancel")
        payment_id = initiated.json()["payment_id"]
        response = self.api.post(
            "/api/v1/advance-emi/cancel/",
            {"payment_id": payment_id},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        payment = AutoPayment.objects.get(pk=payment_id)
        self.assertEqual(payment.status, "cancelled")
        self.assertEqual(payment.allocations.get().allocation_status, "released")
        self.order.update({"status": "paid", "amount_paid": self.order["amount"]})
        unsafe = self.initiate(numbers=(6,), key="advance-emi-idem-cancel-2")
        self.assertEqual(unsafe.status_code, 201, unsafe.content)
        payment_id = unsafe.json()["payment_id"]
        self.order.update({"status": "paid", "amount_paid": 1500000})
        response = self.api.post(
            "/api/v1/advance-emi/cancel/",
            {"payment_id": payment_id},
            format="json",
        )
        self.assertEqual(response.status_code, 409, response.content)

    def test_refund_and_reversal_restore_the_schedule_and_are_replay_safe(self):
        initiated = self.initiate(key="advance-emi-idem-refund")
        self.assertEqual(initiated.status_code, 201, initiated.content)
        self.assertEqual(
            self.signed_webhook("payment.captured", self.capture).status_code, 200
        )
        refund = {
            "id": "rfnd_AdvanceTest",
            "payment_id": self.capture["id"],
            "amount": 500000,
            "currency": "INR",
            "status": "pending",
        }
        created = self.signed_webhook("refund.created", refund)
        self.assertEqual(created.status_code, 200, created.content)
        processed = {**refund, "status": "processed"}
        first_refund = self.signed_webhook("refund.processed", processed)
        self.assertEqual(first_refund.status_code, 200, first_refund.content)
        replay_refund = self.signed_webhook("refund.processed", processed)
        self.assertEqual(replay_refund.status_code, 200, replay_refund.content)

        payment = AutoPayment.objects.get(pk=initiated.json()["payment_id"])
        payment.refresh_from_db()
        self.assertEqual(payment.status, "partially_refunded")
        self.assertEqual(payment.refunded_amount, Decimal("5000.00"))
        self.schedules[0].refresh_from_db()
        self.schedules[1].refresh_from_db()
        self.assertEqual(self.schedules[0].status, "paid_advance")
        self.assertEqual(self.schedules[0].paid_amount, Decimal("15000.00"))
        self.assertEqual(self.schedules[1].status, "partial")
        self.assertEqual(self.schedules[1].paid_amount, Decimal("10000.00"))

        reversed_payment = {**self.capture, "status": "reversed"}
        response = self.signed_webhook("payment.reversed", reversed_payment)
        self.assertEqual(response.status_code, 200, response.content)
        payment.refresh_from_db()
        self.assertEqual(payment.status, "reversed")
        for schedule in self.schedules[:2]:
            schedule.refresh_from_db()
            self.assertEqual(schedule.paid_amount, Decimal("0.00"))
            self.assertEqual(schedule.status, "due")

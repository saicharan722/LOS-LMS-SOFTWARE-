from django.test import override_settings
import hashlib
import hmac
import json
import secrets
from unittest.mock import patch
from django.test import TestCase
from .domain import fixture
from .models import Workspace, PaymentOrder


@override_settings(LEGACY_API_ENABLED=True)
class HostedCheckoutTests(TestCase):
    """Provider boundary tests with signed synthetic events; no network or money movement."""

    def setUp(self):
        self.secret = secrets.token_hex(32)
        self.env = patch.dict(
            "os.environ",
            {
                "RAZORPAY_KEY_ID": "test_account",
                "RAZORPAY_KEY_SECRET": secrets.token_hex(24),
                "RAZORPAY_WEBHOOK_SECRET": self.secret,
            },
        )
        self.env.start()
        self.addCleanup(self.env.stop)
        self.workspace = Workspace.objects.create(demo=False, data=fixture())
        self.loan = self.workspace.data["applications"][1]
        interest = round(self.loan["outstanding"] * self.loan["rate"] / 1200)
        self.order = PaymentOrder.objects.create(
            id="order_TestCapture",
            workspace=self.workspace,
            owner=self.loan["owner"],
            loan=self.loan["id"],
            due=self.loan["due"],
            amount=self.loan["emi"],
            principal=self.loan["emi"] - interest,
            interest=interest,
            balance_before=self.loan["outstanding"],
        )
        self.entity = {
            "id": "pay_TestCapture",
            "order_id": self.order.id,
            "status": "captured",
            "captured": True,
            "currency": "INR",
            "amount": self.order.amount * 100,
            "method": "upi",
        }

    def deliver(self, entity, valid=True):
        raw = json.dumps(
            {"event": "payment.captured", "payload": {"payment": {"entity": entity}}}
        )
        sig = hmac.new(
            (self.secret if valid else "invalid-test-signing-key").encode(),
            raw.encode(),
            hashlib.sha256,
        ).hexdigest()
        return self.client.post(
            "/api/payments/webhook",
            data=raw,
            content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE=sig,
        )

    def test_capture_is_atomic_and_replay_safe(self):
        before = len(self.workspace.data["payments"])
        self.assertEqual(self.deliver(self.entity).status_code, 200)
        self.assertEqual(self.deliver(self.entity).status_code, 200)
        self.workspace.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual(len(self.workspace.data["payments"]), before + 1)
        self.assertEqual(self.order.state, "captured")
        a = next(
            a for a in self.workspace.data["applications"] if a["id"] == self.loan["id"]
        )
        self.assertEqual(
            a["outstanding"], self.order.balance_before - self.order.principal
        )

    def test_signature_amount_and_currency_checks(self):
        self.assertEqual(self.deliver(self.entity, False).status_code, 401)
        self.assertEqual(self.deliver({**self.entity, "amount": 100}).status_code, 404)
        self.assertEqual(
            self.deliver({**self.entity, "currency": "USD"}).status_code, 409
        )
        self.assertEqual(
            self.deliver({**self.entity, "captured": False}).status_code, 409
        )
        self.order.refresh_from_db()
        self.assertEqual(self.order.state, "created")

    def test_demo_is_separate_from_real_checkout(self):
        demo = self.client.get("/api/portal").json()["data"]
        a = demo["applications"][1]
        r = self.client.post(
            "/api/payments",
            data=json.dumps({"action": "order", "loan": a["id"], "due": a["due"]}),
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 403)

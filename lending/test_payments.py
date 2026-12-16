from django.test import override_settings
import hashlib
import hmac
from io import BytesIO
import json
import secrets
from unittest.mock import patch
from django.test import TestCase
from .domain import fixture
from .models import Workspace, PaymentOrder
from .payments import configured, create_order
from .rest.workspace import snapshot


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

    def test_private_customer_test_checkout_does_not_require_webhook_secret(self):
        test_key_id = "rzp_test_private_checkout"
        self.order.delete()
        with patch.dict(
            "os.environ",
            {
                "RAZORPAY_MODE": "test",
                "RAZORPAY_KEY_ID": test_key_id,
                "RAZORPAY_KEY_SECRET": "test-secret",
            },
            clear=True,
        ):
            self.assertTrue(configured(self.workspace))
            self.assertTrue(
                snapshot(self.workspace, self.loan["owner"])["paymentsEnabled"]
            )
            amount = min(
                self.loan["emi"],
                self.loan["outstanding"]
                + round(self.loan["outstanding"] * self.loan["rate"] / 1200),
            )
            with patch(
                "lending.payments.identity",
                return_value=(self.workspace.pk, self.loan["owner"]),
            ), patch(
                "lending.payments.provider",
                return_value={
                    "id": "order_PrivateCustomerCheckout",
                    "amount": amount * 100,
                    "currency": "INR",
                },
            ) as provider_request:
                order = create_order(
                    None,
                    {"loan": self.loan["id"], "due": self.loan["due"]},
                )
                provider_request.assert_called_once()

        with patch.dict(
            "os.environ",
            {
                "RAZORPAY_MODE": "test",
                "RAZORPAY_KEY_ID": "rzp_live_not_allowed",
                "RAZORPAY_KEY_SECRET": "live-secret",
            },
            clear=True,
        ):
            self.assertFalse(configured(self.workspace))

        self.assertEqual(order["key"], test_key_id)
        self.assertEqual(order["amount"], amount * 100)
        self.assertNotIn("test-secret", order.values())

    def test_demo_customer_can_use_razorpay_test_checkout_only(self):
        test_secret = secrets.token_hex(24)
        amount = 0
        order_payload = {}
        payment_payload = {}
        with patch.dict(
            "os.environ",
            {
                "RAZORPAY_KEY_ID": "rzp_test_demo_checkout",
                "RAZORPAY_KEY_SECRET": test_secret,
            },
            clear=True,
        ):
            demo = self.client.get("/api/portal").json()["data"]
            workspace = Workspace.objects.filter(demo=True).latest("created_at")
            self.assertTrue(snapshot(workspace, demo["me"]["id"])["paymentsEnabled"])
            with patch.dict(
                "os.environ",
                {
                    "RAZORPAY_KEY_ID": "rzp_live_disabled",
                    "RAZORPAY_KEY_SECRET": test_secret,
                    "RAZORPAY_WEBHOOK_SECRET": self.secret,
                },
                clear=True,
            ):
                self.assertFalse(configured(workspace))
            loan = next(
                row
                for row in demo["applications"]
                if row["stage"] == "Disbursed" and row["outstanding"] > 0
            )
            interest = round(loan["outstanding"] * loan["rate"] / 1200)
            amount = min(loan["emi"], loan["outstanding"] + interest)
            order_payload = {
                "id": "order_DemoCheckout001",
                "amount": amount * 100,
                "currency": "INR",
            }
            payment_payload = {
                "id": "pay_DemoCapture001",
                "order_id": order_payload["id"],
                "status": "captured",
                "captured": True,
                "currency": "INR",
                "amount": amount * 100,
                "method": "upi",
            }
            with patch(
                "lending.payments.urlopen",
                side_effect=[
                    BytesIO(json.dumps(order_payload).encode()),
                    BytesIO(json.dumps(payment_payload).encode()),
                ],
            ):
                order_response = self.client.post(
                    "/api/payments",
                    data=json.dumps(
                        {
                            "action": "order",
                            "loan": loan["id"],
                            "due": loan["due"],
                        }
                    ),
                    content_type="application/json",
                )
                self.assertEqual(order_response.status_code, 200, order_response.content)
                order = order_response.json()
                signature = hmac.new(
                    test_secret.encode(),
                    f"{order['order']}|{payment_payload['id']}".encode(),
                    hashlib.sha256,
                ).hexdigest()
                verify_response = self.client.post(
                    "/api/payments",
                    data=json.dumps(
                        {
                            "action": "verify",
                            "razorpay_order_id": order["order"],
                            "razorpay_payment_id": payment_payload["id"],
                            "razorpay_signature": signature,
                        }
                    ),
                    content_type="application/json",
                )

        self.assertEqual(verify_response.status_code, 200, verify_response.content)
        self.assertIn("No real funds were moved", verify_response.json()["message"])
        workspace.refresh_from_db()
        payment_order = PaymentOrder.objects.get(pk=order_payload["id"])
        self.assertEqual(payment_order.state, "captured")
        sample_payment = next(
            payment
            for payment in workspace.data["payments"]
            if payment["id"] == verify_response.json()["reference"]
        )
        self.assertIn("Razorpay Test", sample_payment["method"])
        self.assertEqual(sample_payment["status"], "Successful")
        self.assertIn(
            "No real funds were moved",
            next(
                notice["text"]
                for notice in workspace.data["notices"]
                if notice["title"] == "DEMO payment received"
            ),
        )

from django.test import override_settings

"""Test invariants against isolated databases; never touch a live institution."""

import base64
import json
from django.test import Client, TestCase
from .models import AuditEvent


@override_settings(LEGACY_API_ENABLED=True)
class LendingWorkflowTests(TestCase):
    def setUp(self):
        self.snapshot = self.client.get("/api/portal").json()["data"]

    def post(self, action, **fields):
        return self.client.post(
            "/api/portal",
            data=json.dumps(dict(action=action, **fields)),
            content_type="application/json",
        )

    def good(self, action, **fields):
        response = self.post(action, **fields)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def switch(self, role):
        return self.good("switch_role", role=role)

    def test_application_to_disbursement(self):
        r = self.good(
            "apply",
            product="PR-100",
            amount=500000,
            tenure=60,
            income=100000,
            obligations=5000,
            employment="Salaried",
            employer="Test Employer",
            consent=True,
        )
        rid = r["reference"]
        self.assertEqual(r["data"]["applications"][0]["stage"], "Submitted")
        doc = self.good(
            "upload",
            app=rid,
            category="Identity proof",
            name="proof.pdf",
            content=base64.b64encode(b"%PDF-1.4\nSample test file").decode(),
        )["data"]["documents"][0]
        self.switch("Loan Officer")
        self.good(
            "verify_document", id=doc["id"], status="Verified", note="Record inspected."
        )
        for _ in range(5):
            step = self.good(
                "process",
                id=rid,
                score=780,
                recommended=500000,
                note="Financial evidence reviewed.",
            )
        self.assertEqual(step["data"]["applications"][0]["stage"], "Awaiting decision")
        self.assertEqual(
            self.post(
                "decision", id=rid, decision="Approved", note="Officer not authorized."
            ).status_code,
            403,
        )
        self.switch("Credit Manager")
        self.good(
            "decision",
            id=rid,
            decision="Approved",
            amount=450000,
            tenure=60,
            rate=8.5,
            note="Repayment capacity is sufficient.",
        )
        self.good("sanction", id=rid)
        self.switch("Customer")
        self.good("accept", id=rid)
        self.switch("Administrator")
        result = self.good("disburse", id=rid)
        a = result["data"]["applications"][0]
        self.assertEqual(a["stage"], "Disbursed")
        self.assertEqual(a["outstanding"], 450000)
        self.assertGreater(AuditEvent.objects.count(), 10)

    def test_customer_cannot_approve_or_configure(self):
        for action in ["decision", "product", "policy", "user"]:
            self.assertEqual(
                self.post(
                    action, id=self.snapshot["applications"][0]["id"]
                ).status_code,
                403,
            )

    def test_payment_posting_and_duplicate_prevention(self):
        a = next(a for a in self.snapshot["applications"] if a["stage"] == "Disbursed")
        d = self.good("pay", id=a["id"], due=a["due"])["data"]
        p = d["payments"][0]
        self.assertEqual(p["amount"], p["principal"] + p["interest"])
        updated = next(x for x in d["applications"] if x["id"] == a["id"])
        self.assertEqual(updated["outstanding"], a["outstanding"] - p["principal"])
        self.assertEqual(self.post("pay", id=a["id"], due=a["due"]).status_code, 400)

    def test_document_isolation_and_signature_validation(self):
        aid = self.snapshot["applications"][0]["id"]
        self.assertEqual(
            self.post(
                "upload",
                app=aid,
                name="fake.pdf",
                category="Identity proof",
                content=base64.b64encode(b"not a document").decode(),
            ).status_code,
            400,
        )
        raw = b"%PDF-1.4\nprivate test record"
        doc = self.good(
            "upload",
            app=aid,
            name="proof.pdf",
            category="Identity proof",
            content=base64.b64encode(raw).decode(),
        )["data"]["documents"][0]
        self.assertEqual(
            b"".join(self.client.get("/api/documents/" + doc["id"]).streaming_content),
            raw,
        )
        other = Client()
        other.get("/api/portal")
        self.assertEqual(other.get("/api/documents/" + doc["id"]).status_code, 404)

    def test_customer_registration_recovery_and_scope(self):
        r = self.good(
            "register",
            name="Example Customer",
            email="customer@example.test",
            password="ValidLongTest42",
        )
        self.assertFalse(r["data"]["demo"])
        self.assertEqual(r["data"]["applications"], [])
        self.assertEqual(len(r["data"]["profiles"]), 1)
        self.assertEqual(
            self.post("switch_role", role="Administrator").status_code, 403
        )
        self.good("logout")
        self.good("login", email="customer@example.test", password="ValidLongTest42")
        self.good("logout")
        reset = self.good(
            "reset",
            email="customer@example.test",
            password="DifferentLongTest42",
            recovery=r["recovery"],
        )
        self.assertNotEqual(reset["recovery"], r["recovery"])
        self.assertEqual(
            self.post(
                "login", email="customer@example.test", password="ValidLongTest42"
            ).status_code,
            401,
        )
        self.good(
            "login", email="customer@example.test", password="DifferentLongTest42"
        )

    def test_credit_approval_requires_recommendation(self):
        self.switch("Credit Manager")
        self.assertEqual(
            self.post(
                "decision",
                id=self.snapshot["applications"][0]["id"],
                decision="Approved",
                note="Missing recommendation.",
            ).status_code,
            400,
        )

    def test_product_changes_preserve_existing_terms(self):
        p = dict(self.snapshot["products"][0])
        p["rate"] = 9.7
        self.switch("Administrator")
        r = self.good("product", **p)
        self.assertEqual(r["data"]["products"][0]["rate"], 9.7)
        self.assertEqual(
            next(a for a in r["data"]["applications"] if a["product"] == p["name"])[
                "rate"
            ],
            8.5,
        )

    def test_support_ticket_conversation(self):
        t = self.good(
            "ticket",
            subject="Payment question",
            description="Please explain the next due date.",
            category="Payment support",
        )["data"]["tickets"][0]
        self.switch("Loan Officer")
        self.good(
            "reply",
            id=t["id"],
            text="Your upcoming due date is on the repayment schedule.",
            resolve=True,
        )
        r = self.switch("Customer")
        self.assertEqual(r["data"]["tickets"][0]["status"], "Resolved")
        self.assertEqual(len(r["data"]["tickets"][0]["messages"]), 2)

from django.test import override_settings

"""Financial servicing invariants. All tests use isolated workspaces and a test database."""

import io
import json
from datetime import date, timedelta
from django.core.management import call_command
from django.test import TestCase
from .finance import today, next_due
from .models import Workspace, PaymentOrder, AuditEvent


@override_settings(LEGACY_API_ENABLED=True)
class FinanceWorkflowTests(TestCase):
    def setUp(self):
        self.customer = self.client.get("/api/portal").json()["data"]
        self.finance = self.good("switch_role", role="Finance Manager")["data"]
        self.wid = self.client.session["demo_workspace"]

    def post(self, action, **b):
        return self.client.post(
            "/api/portal",
            data=json.dumps({"action": action, **b}),
            content_type="application/json",
        )

    def good(self, action, **b):
        r = self.post(action, **b)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def state(self):
        return self.client.get("/api/portal").json()["data"]

    def active(self):
        return next(
            a
            for a in self.finance["applications"]
            if a["owner"] == "customer-demo" and a["stage"] == "Disbursed"
        )

    def unmatched(self):
        closed = {
            e["receipt"]
            for e in self.finance["finance"]["entries"]
            if e["status"] == "Matched"
        }
        return next(p for p in self.finance["payments"] if p["id"] not in closed)

    def row(self, r, p, **extra):
        return {
            "reference": r,
            "receipt": p["id"],
            "amount": p["amount"],
            "settledOn": today(),
            **extra,
        }

    def balances(self):
        return {a["id"]: a["outstanding"] for a in self.state()["applications"]}

    def test_role_scope_and_private_documents(self):
        self.assertEqual(self.finance["documents"], [])
        self.assertNotIn("Rejected", [a["stage"] for a in self.finance["applications"]])
        self.assertEqual(self.finance["products"], [])
        self.assertTrue(
            all(
                a["income"] == 0 and a["score"] == 0
                for a in self.finance["applications"]
            )
        )
        self.assertTrue(
            all(
                not p["email"]
                for p in self.finance["profiles"]
                if p["id"] != self.finance["me"]["id"]
            )
        )
        self.assertEqual(
            self.client.get(
                "/api/documents/" + self.customer["documents"][0]["id"]
            ).status_code,
            404,
        )
        for op in [
            "decision",
            "process",
            "sanction",
            "verify_document",
            "policy",
            "product",
            "user",
            "pay",
        ]:
            self.assertEqual(
                self.post(op, id=self.customer["applications"][0]["id"]).status_code,
                403,
            )
        customer = self.good("switch_role", role="Customer")["data"]
        self.assertEqual(customer["finance"]["entries"], [])
        self.assertTrue(
            all(a["owner"] == customer["me"]["id"] for a in customer["applications"])
        )
        self.assertEqual(self.post("bank_import", rows=[]).status_code, 403)

    def test_posting_requires_acceptance_and_unique_transfer(self):
        a, b = [a for a in self.finance["applications"] if a["stage"] == "Accepted"][:2]
        self.assertEqual(
            self.post(
                "disburse", id=self.active()["id"], bankReference="BANK-X-1004"
            ).status_code,
            403,
        )
        self.assertEqual(
            self.post(
                "disburse",
                id=a["id"],
                bankReference="BANK-X-1004",
                settledOn="2002-04-03",
            ).status_code,
            403,
        )
        self.assertEqual(
            self.post(
                "disburse",
                id=a["id"],
                bankReference="Bank-X-1004",
                settledOn=today(),
                fundsTransferred=True,
            ).status_code,
            403,
        )
        self.assertEqual(
            self.post("disburse", id=b["id"], bankReference="bank-x-1004").status_code,
            403,
        )
        self.assertEqual(
            self.post("disburse", id=a["id"], bankReference="BANK-X-1005").status_code,
            403,
        )
        self.assertEqual(
            AuditEvent.objects.filter(workspace_id=self.wid, action="disburse").count(),
            0,
        )

    def test_confirmed_bank_payment_and_duplicate_protection(self):
        a = self.active()
        payload = dict(
            id=a["id"],
            due=a["due"],
            amount=a["emi"],
            bankReference="UTR-IN-0012",
            settledOn=today(),
            confirmed=True,
        )
        self.assertEqual(
            self.post("record_collection", **{**payload, "amount": 1}).status_code, 400
        )
        self.assertEqual(
            self.post(
                "record_collection", **{**payload, "confirmed": False}
            ).status_code,
            400,
        )
        r = self.good("record_collection", **payload)
        p = r["data"]["payments"][0]
        after = next(x for x in r["data"]["applications"] if x["id"] == a["id"])
        self.assertEqual(p["principal"] + p["interest"], p["amount"])
        self.assertEqual(after["outstanding"], a["outstanding"] - p["principal"])
        self.assertEqual(p["balanceAfter"], after["outstanding"])
        self.assertEqual(p["dueDate"], a["due"])
        self.assertEqual(after["due"], next_due(a["due"]))
        self.assertEqual(r["data"]["finance"]["entries"][0]["receipt"], p["id"])
        self.assertEqual(r["data"]["finance"]["entries"][0]["status"], "Matched")
        self.assertEqual(self.post("record_collection", **payload).status_code, 409)
        self.assertEqual(
            self.post(
                "record_collection", **{**payload, "due": after["due"]}
            ).status_code,
            409,
        )
        customer = self.good("switch_role", role="Customer")["data"]
        self.assertEqual(customer["payments"][0]["id"], p["id"])
        self.assertTrue(
            any(n["title"] == "Bank payment received" for n in customer["notices"])
        )

    def test_unresolved_hosted_order_prevents_offline_double_posting(self):
        a = self.active()
        PaymentOrder.objects.create(
            id="order_TestPending",
            workspace_id=self.wid,
            owner=a["owner"],
            loan=a["id"],
            due=a["due"],
            amount=a["emi"],
            principal=1,
            interest=a["emi"] - 1,
            balance_before=a["outstanding"],
        )
        r = self.post(
            "record_collection",
            id=a["id"],
            due=a["due"],
            amount=a["emi"],
            bankReference="UTR-IN-0020",
            settledOn=today(),
            confirmed=True,
        )
        self.assertEqual(r.status_code, 409)
        self.assertEqual(len(self.state()["payments"]), len(self.finance["payments"]))

    def test_statement_matching_does_not_post_cash(self):
        p = self.unmatched()
        before = self.balances()
        r = self.good(
            "bank_import",
            rows=[
                self.row("REF-100001", p),
                self.row("REF-100002", p),
                self.row("REF-100003", p, receipt=""),
                self.row("REF-100004", p, receipt="TXN-UNKNOWN"),
            ],
        )
        entries = {e["reference"]: e for e in r["data"]["finance"]["entries"]}
        self.assertEqual(entries["REF-100001"]["status"], "Matched")
        self.assertEqual(entries["REF-100002"]["status"], "Exception")
        self.assertEqual(entries["REF-100003"]["status"], "Unmatched")
        self.assertEqual(entries["REF-100004"]["status"], "Unmatched")
        self.assertEqual(self.balances(), before)
        self.assertEqual(len(r["data"]["payments"]), len(self.finance["payments"]))

    def test_batch_validation_is_atomic(self):
        p = self.unmatched()
        n = len(self.finance["finance"]["entries"])
        r = self.post(
            "bank_import",
            rows=[self.row("REF-IMPORT01", p), self.row("REF-IMPORT01", p)],
        )
        self.assertEqual(r.status_code, 409)
        self.assertEqual(len(self.state()["finance"]["entries"]), n)
        for invalid in [
            dict(amount=-1),
            dict(amount="12.345"),
            dict(settledOn="2025-02-30"),
            dict(settledOn="2099-12-31"),
            dict(reference="x"),
        ]:
            self.assertEqual(
                self.post(
                    "bank_import",
                    rows=[
                        self.row("REF-IMPORT02", p),
                        self.row("REF-IMPORT03", p, **invalid),
                    ],
                ).status_code,
                400,
            )
            self.assertEqual(len(self.state()["finance"]["entries"]), n)

    def test_exception_review_cannot_force_wrong_amount(self):
        p = self.unmatched()
        r = self.good(
            "bank_import", rows=[self.row("REF-DIFF-001", p, amount=p["amount"] + 1)]
        )
        e = r["data"]["finance"]["entries"][0]
        self.assertEqual(e["status"], "Exception")
        self.assertEqual(
            self.post(
                "bank_review",
                id=e["id"],
                expectedStatus="Exception",
                operation="match",
                receipt=p["id"],
                note="Try to force a mismatch.",
            ).status_code,
            400,
        )
        closed = self.good(
            "bank_review",
            id=e["id"],
            expectedStatus="Exception",
            operation="exclude",
            note="Bank confirms this is a non-loan credit.",
        )["data"]["finance"]["entries"][0]
        self.assertEqual(closed["status"], "Excluded")
        self.assertEqual(len(closed["history"]), 2)
        self.assertEqual(
            self.post(
                "bank_review",
                id=e["id"],
                expectedStatus="Exception",
                operation="exclude",
                note="Stale review",
            ).status_code,
            409,
        )
        reopen = self.good(
            "bank_review",
            id=e["id"],
            expectedStatus="Excluded",
            operation="reopen",
            note="New supporting evidence received.",
        )["data"]["finance"]["entries"][0]
        self.assertEqual(reopen["status"], "Unmatched")
        self.assertEqual(reopen["originalReceipt"], p["id"])

    def test_relink_keeps_original_import(self):
        p = self.unmatched()
        e = self.good(
            "bank_import", rows=[self.row("REF-LINK-001", p, receipt="UNKNOWN-RECEIPT")]
        )["data"]["finance"]["entries"][0]
        r = self.good(
            "bank_review",
            id=e["id"],
            expectedStatus="Unmatched",
            operation="match",
            receipt=p["id"],
            note="Bank reference verified against the receipt.",
        )["data"]["finance"]["entries"][0]
        self.assertEqual(r["originalReceipt"], "UNKNOWN-RECEIPT")
        self.assertEqual(r["receipt"], p["id"])
        self.assertEqual(r["status"], "Matched")

    def test_reminders_and_followups_are_scoped_and_deduplicated(self):
        a = self.active()
        self.good("collection_reminder", id=a["id"], due=a["due"])
        self.assertEqual(
            self.post("collection_reminder", id=a["id"], due=a["due"]).status_code, 409
        )
        fields = dict(
            id=a["id"], followUpOn=today(), note="Confirm repayment with the branch."
        )
        r = self.good("collection_followup", **fields)
        event = r["data"]["finance"]["events"][0]
        self.assertEqual(event["type"], "Follow-up")
        self.good("close_followup", id=event["id"])
        self.assertEqual(self.post("close_followup", id=event["id"]).status_code, 400)
        self.assertEqual(
            self.post(
                "collection_followup",
                **{
                    **fields,
                    "followUpOn": (
                        date.fromisoformat(today()) + timedelta(days=100)
                    ).isoformat(),
                },
            ).status_code,
            400,
        )
        customer = self.good("switch_role", role="Customer")["data"]
        self.assertEqual(customer["finance"]["events"], [])
        self.assertTrue(
            any(
                n["owner"] == customer["me"]["id"]
                and n["title"] == "Upcoming EMI reminder"
                for n in customer["notices"]
            )
        )

    def test_scheduler_dry_run_and_repeat_safety(self):
        before = Workspace.objects.get(pk=self.wid).data
        out = io.StringIO()
        call_command("send_emi_reminders", dry_run=True, include_demo=True, stdout=out)
        self.assertIn("Dry run", out.getvalue())
        self.assertEqual(Workspace.objects.get(pk=self.wid).data, before)
        call_command("send_emi_reminders", include_demo=True, stdout=out)
        after = Workspace.objects.get(pk=self.wid).data
        self.assertGreater(len(after["notices"]), len(before["notices"]))
        call_command("send_emi_reminders", include_demo=True, stdout=out)
        self.assertEqual(Workspace.objects.get(pk=self.wid).data, after)

    def test_private_customer_never_receives_demo_finance(self):
        r = self.good(
            "register",
            name="Private User",
            email="private-finance@example.test",
            password="SecureTestPassword42",
        )["data"]
        self.assertFalse(r["demo"])
        self.assertEqual(
            r["finance"],
            {"version": 1, "disbursements": [], "entries": [], "events": []},
        )
        self.assertEqual(r["applications"], [])
        self.assertEqual(
            self.post("switch_role", role="Finance Manager").status_code, 403
        )

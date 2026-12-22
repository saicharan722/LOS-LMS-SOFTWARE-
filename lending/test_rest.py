"""Native DRF contract tests; no external mail, bank credentials, or fund movement."""

import io
import re
from datetime import date, timedelta
from django.core.cache import cache
from django.core import mail
from django.test import TestCase, override_settings
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken
from openpyxl import load_workbook
from .models import Membership


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    EMAIL_HOST="mail.example.test",
    EMAIL_HOST_USER="smtp-test-user",
    EMAIL_HOST_PASSWORD="smtp-test-password",
    SMTP_FROM="POTLA Finance <no-reply@example.test>",
)
class UnifiedRestTests(TestCase):
    def setUp(self):
        cache.clear()
        mail.outbox.clear()
        self.api = APIClient(enforce_csrf_checks=True)
        self.api.get("/")
        self.jwt = ""
        self.base = "/api/v1/"
        r = self.send("auth/demo/", {})
        self.assertEqual(r.status_code, 200, r.content)
        self.use(r)
        self.admin = r.json()["data"]

    def use(self, response):
        self.jwt = response.json()["access"]
        self.api.credentials(HTTP_AUTHORIZATION="Bearer " + self.jwt)

    def send(self, path, body, method="post"):
        return getattr(self.api, method)(
            self.base + path,
            body,
            format="json",
            HTTP_X_CSRFTOKEN=self.api.cookies["csrftoken"].value,
        )

    def ok(self, path, body):
        r = self.send(path, body)
        self.assertIn(r.status_code, (200, 201), r.content)
        return r.json()

    def role(self, role):
        r = self.send("workspace/role/", {"role": role})
        self.assertEqual(r.status_code, 200, r.content)
        self.use(r)
        return r.json()["data"]

    def verified_pan_token(self, pan, email):
        started = self.send(
            "customers/check-pan-duplicate/",
            {"pan_number": pan, "email": email},
        )
        self.assertEqual(started.status_code, 200, started.content)
        code = re.search(r"code is (\d{6})", mail.outbox[-1].body).group(1)
        verified = self.send(
            "customers/verify-pan-duplicate/",
            {"challenge": started.json()["challenge"], "code": code},
        )
        self.assertEqual(verified.status_code, 200, verified.content)
        return verified.json()["registration_token"]

    def test_native_stack_is_served(self):
        html = self.api.get("/").content.decode()
        self.assertIn("bootstrap.bundle.min.js", html)
        self.assertIn("workspace/app.js", html)
        self.assertNotIn("portal.js", html)
        self.assertNotIn("React", html)
        self.assertEqual(self.api.get("/api/portal").status_code, 410)
        self.assertEqual(self.admin["stack"]["authentication"], "JWT")

    def test_jwt_required_and_expiry_enforced(self):
        self.assertEqual(APIClient().get(self.base + "workspace/").status_code, 401)
        expired = AccessToken(self.jwt)
        expired.set_exp(lifetime=timedelta(seconds=-10))
        self.api.credentials(HTTP_AUTHORIZATION="Bearer " + str(expired))
        self.assertEqual(self.api.get(self.base + "workspace/").status_code, 401)

    def test_refresh_rotation_and_replay(self):
        old = self.api.cookies["lendora_refresh"].value
        r = self.send("auth/refresh/", {})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertNotIn("refresh", r.json())
        self.assertNotEqual(self.api.cookies["lendora_refresh"].value, old)
        self.assertTrue(r.cookies["lendora_refresh"]["httponly"])
        self.api.cookies["lendora_refresh"] = old
        self.assertIn(self.send("auth/refresh/", {}).status_code, (401, 403))

    def test_refresh_and_login_require_csrf(self):
        r = self.api.post(self.base + "auth/refresh/", {}, format="json")
        self.assertEqual(r.status_code, 403)
        r = self.api.post(self.base + "auth/demo/", {}, format="json")
        self.assertEqual(r.status_code, 403)

    def test_logout_revokes_outstanding_access(self):
        self.ok("auth/logout/", {})
        self.assertEqual(self.api.get(self.base + "workspace/").status_code, 401)

    def test_role_switch_revokes_previous_token(self):
        old = self.jwt
        d = self.role("Finance Manager")
        self.assertEqual(d["documents"], [])
        self.api.credentials(HTTP_AUTHORIZATION="Bearer " + old)
        self.assertEqual(self.api.get(self.base + "users/").status_code, 401)

    def test_private_registration_cannot_choose_role(self):
        email = "borrower@unit.test"
        token = self.verified_pan_token("ABCDX1234Z", email)
        r = self.send(
            "auth/register/",
            {
                "name": "Private Borrower",
                "email": email,
                "password": "NativeAccountTest42",
                "mobile": "9876543210",
                "pan": "ABCDX1234Z",
                "pan_verification_token": token,
                "date_of_birth": "1990-04-15",
                "address": "12 Example Road, Pune",
                "customer_type": "Individual",
                "role": "Administrator",
            },
        )
        self.assertEqual(r.status_code, 201, r.content)
        self.use(r)
        self.assertFalse(r.json()["data"]["demo"])
        self.assertEqual(r.json()["data"]["role"], "Customer")
        self.assertEqual(r.json()["data"]["applications"], [])
        self.assertNotIn(
            "sessionid", dict((k, v) for k, v in self.api.cookies.items() if v.value)
        )
        self.assertEqual(
            self.send("workspace/role/", {"role": "Administrator"}).status_code, 403
        )
        self.assertEqual(self.api.get(self.base + "audit/").status_code, 403)
        reset = self.send(
            "auth/reset/",
            {
                "email": "borrower@unit.test",
                "password": "RotatedNativePassword43",
                "recovery": r.json()["recovery"],
            },
        )
        self.assertEqual(reset.status_code, 200)
        self.assertEqual(self.api.get(self.base + "workspace/").status_code, 401)

    def test_rest_los_to_lms(self):
        self.role("Customer")
        workspace = Membership.objects.select_related("workspace").get(
            actor=self.admin["me"]["id"], workspace__demo=True
        ).workspace
        app = self.ok(
            "applications/",
            {
                "product": self.admin["products"][0]["id"],
                "amount": 700000,
                "tenure": 84,
                "employment": "Salaried",
                "employer": "Integration Test Ltd",
                "income": 100000,
                "obligations": 2000,
                "propertyValue": 2000000,
                "consent": True,
            },
        )
        rid = app["reference"]
        self.assertEqual(app["data"]["applications"][0]["stage"], "Submitted")
        file = SimpleUploadedFile(
            "proof.pdf", b"%PDF-1.4\nTest evidence", content_type="application/pdf"
        )
        r = self.api.post(
            self.base + "documents/",
            {"app": rid, "file": file, "category": "Identity proof"},
            format="multipart",
        )
        self.assertEqual(r.status_code, 201, r.content)
        doc = r.json()["data"]["documents"][0]
        self.role("Loan Officer")
        self.ok(
            "documents/" + doc["id"] + "/review/",
            {"status": "Verified", "note": "Evidence reviewed."},
        )
        for _ in range(5):
            r = self.ok(
                f"applications/{rid}/advance/",
                {"score": 782, "recommended": 650000, "note": "Checks complete."},
            )
        self.assertEqual(r["data"]["applications"][0]["stage"], "Awaiting decision")
        self.assertEqual(
            self.send(
                f"applications/{rid}/decision/",
                {"decision": "Approved", "note": "Unauthorized officer."},
            ).status_code,
            403,
        )
        self.role("Credit Manager")
        workspace.demo = False
        workspace.save(update_fields=["demo"])
        with self.captureOnCommitCallbacks(execute=True):
            self.ok(
                f"applications/{rid}/decision/",
                {
                    "decision": "Approved",
                    "amount": 650000,
                    "rate": 8.5,
                    "tenure": 84,
                    "note": "Income and affordability checks satisfied.",
                },
            )
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(rid, mail.outbox[0].body)
        self.assertIn("Loan Application Approved", mail.outbox[0].subject)
        workspace.demo = True
        workspace.save(update_fields=["demo"])
        self.ok(
            f"applications/{rid}/sanction/",
            {"terms": "Monthly reducing-balance repayment under the signed agreement."},
        )
        self.role("Customer")
        self.ok(f"applications/{rid}/accept/", {})
        self.role("Finance Manager")
        workspace.demo = False
        workspace.save(update_fields=["demo"])
        with self.captureOnCommitCallbacks(execute=True):
            dis = self.ok(
                f"applications/{rid}/disburse/",
                {
                    "bankReference": "DEMO-PAY-10922",
                    "settledOn": date.today().isoformat(),
                    "fundsTransferred": True,
                },
            )
        self.assertEqual(len(mail.outbox), 2)
        self.assertIn(rid, mail.outbox[1].body)
        self.assertIn("Loan Disbursement Confirmed", mail.outbox[1].subject)
        workspace.demo = True
        workspace.save(update_fields=["demo"])
        a = next(x for x in dis["data"]["applications"] if x["id"] == rid)
        self.assertEqual(a["outstanding"], 650000)
        self.role("Customer")
        paid = self.ok("payments/", {"id": rid, "due": a["due"]})
        p = paid["data"]["payments"][0]
        self.assertEqual(p["principal"] + p["interest"], p["amount"])
        self.assertEqual(
            self.send("payments/", {"id": rid, "due": a["due"]}).status_code, 400
        )

    def test_customer_cannot_read_other_receipts_or_kyc(self):
        other = next(p for p in self.admin["payments"] if p["owner"] != "customer-demo")
        self.role("Customer")
        r = self.api.get(self.base + "reports/receipt/", {"id": other["id"]})
        self.assertEqual(r.status_code, 404)
        self.role("Finance Manager")
        r = self.api.get(self.base + "documents/DOC-101/file/")
        self.assertEqual(r.status_code, 404)

    def test_independent_pricing_approval_and_snapshot(self):
        p = self.admin["products"][0]
        r = self.ok(
            "governance/",
            {
                "kind": "Product pricing",
                "target": p["id"],
                "effectiveOn": date.today().isoformat(),
                "proposed": {"rate": 9.43, "fee": p["fee"]},
                "reason": "Annual funding review.",
            },
        )
        gid = r["reference"]
        self.assertEqual(
            self.send(
                "governance/" + gid + "/",
                {"operation": "approve", "note": "Cannot approve own proposal."},
            ).status_code,
            403,
        )
        d = self.role("Credit Manager")
        res = self.ok(
            "governance/" + gid + "/",
            {"operation": "approve", "note": "Independently checked effective rate."},
        )["data"]
        self.assertEqual(
            next(x["rate"] for x in res["products"] if x["id"] == p["id"]), 9.43
        )
        self.assertTrue(all(a["rate"] != 9.43 for a in res["applications"]))

    def test_future_prices_do_not_apply_early(self):
        p = self.admin["products"][0]
        r = self.ok(
            "governance/",
            {
                "kind": "Product pricing",
                "target": p["id"],
                "effectiveOn": (date.today() + timedelta(days=7)).isoformat(),
                "proposed": {"rate": 9.97},
                "reason": "Scheduled pricing review.",
            },
        )
        self.role("Credit Manager")
        d = self.ok(
            "governance/" + r["reference"] + "/",
            {"operation": "approve", "note": "Scheduled future publication."},
        )["data"]
        self.assertEqual(d["governance"][0]["state"], "Scheduled")
        self.assertEqual(
            next(x["rate"] for x in d["products"] if x["id"] == p["id"]), p["rate"]
        )

    def test_export_files_and_pagination(self):
        r = self.api.get(
            self.base + "applications/",
            {"page": 2, "page_size": 3, "ordering": "-amount"},
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()["results"]), 3)
        self.assertGreater(r.json()["count"], 3)
        r = self.api.get(self.base + "reports/portfolio/", {"format_file": "xlsx"})
        self.assertEqual(r.status_code, 200)
        wb = load_workbook(io.BytesIO(b"".join(r.streaming_content)), read_only=True)
        self.assertEqual(wb.active["A3"].value, "Account")
        r = self.api.get(self.base + "reports/applications/")
        self.assertEqual(b"".join(r.streaming_content)[:5], b"%PDF-")

    def test_deactivated_profile_revokes_access(self):
        self.role("Loan Officer")
        m = Membership.objects.get(user_id=AccessToken(self.jwt)["user_id"])
        w = m.workspace
        next(p for p in w.data["profiles"] if p["id"] == m.actor)["active"] = False
        w.save(update_fields=["data"])
        self.assertEqual(self.api.get(self.base + "workspace/").status_code, 401)

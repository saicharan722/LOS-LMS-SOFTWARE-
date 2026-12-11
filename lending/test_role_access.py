from django.test import TestCase
from django.core.cache import cache
from rest_framework.test import APIClient


class RoleAccessTests(TestCase):
    def setUp(self):
        cache.clear()
        self.c = APIClient()
        self.c.get("/")
        self.use(self.c.post("/api/v1/auth/demo/", {}, format="json"))

    def use(self, r):
        self.assertEqual(r.status_code, 200, r.content)
        self.c.credentials(HTTP_AUTHORIZATION="Bearer " + r.json()["access"])
        return r.json()["data"]

    def post(self, path, b):
        return self.c.post("/api/v1/" + path, b, format="json")

    def role(self, r):
        return self.use(self.post("workspace/role/", {"role": r}))

    def test_branch_isolation_on_lists_and_details(self):
        d = self.role("Branch Manager")
        self.assertTrue(d["applications"])
        ids = {p["id"] for p in d["profiles"] if p["branch"] == d["me"]["branch"]}
        self.assertTrue(all(a["owner"] in ids for a in d["applications"]))
        self.assertEqual(
            self.c.get("/api/v1/applications/LN-2026-0921/").status_code, 404
        )
        self.assertEqual(self.c.get("/api/v1/documents/DOC-101/file/").status_code, 404)

    def test_support_has_no_financial_or_kyc_access(self):
        d = self.role("Customer Support Executive")
        self.assertEqual(d["applications"], [])
        self.assertEqual(d["payments"], [])
        self.assertEqual(d["documents"], [])
        self.assertEqual(self.c.get("/api/v1/reports/collections/").status_code, 403)
        self.assertEqual(
            self.post(
                "applications/LN-2026-1048/advance/",
                {"score": 780, "note": "Not permitted."},
            ).status_code,
            403,
        )

    def test_demo_workspace_hides_super_and_system_administrator_roles(self):
        d = self.role("Administrator")
        self.assertNotIn("Super Administrator", d["workspaceRoles"])
        self.assertNotIn("System Administrator", d["workspaceRoles"])

    def test_custom_role_template_cannot_gain_approval(self):
        b = {
            "name": "Document reviewer",
            "base": "Loan Officer",
            "permissions": ["dashboard.read", "applications.decide"],
        }
        self.assertEqual(self.post("roles/", b).status_code, 400)
        b["permissions"] = ["dashboard.read", "documents.read", "documents.verify"]
        self.assertEqual(self.post("roles/", b).status_code, 201)
        self.assertEqual(
            self.post(
                "users/",
                {
                    "name": "Review Employee",
                    "email": "review@example.test",
                    "role": b["name"],
                    "branch": "Hyderabad",
                    "active": True,
                },
            ).status_code,
            201,
        )
        d = self.role("Document reviewer")
        self.assertEqual(d["role"], "Loan Officer")
        self.assertEqual(d["displayRole"], "Document reviewer")
        self.assertEqual(d["applications"], [])
        self.assertTrue(d["documents"])
        self.assertEqual(
            self.post("applications/LN-2026-1048/advance/", {"score": 780}).status_code,
            403,
        )
        self.assertEqual(
            self.post(
                "documents/DOC-101/review/",
                {"status": "Verified", "note": "Reviewed evidence."},
            ).status_code,
            200,
        )

    def test_sysadmin_cannot_escalate_or_approve(self):
        self.role("System Administrator")
        self.assertEqual(
            self.post(
                "users/",
                {
                    "name": "New Admin",
                    "role": "Super Administrator",
                    "email": "not-allowed@example.test",
                    "active": True,
                },
            ).status_code,
            403,
        )
        self.assertEqual(
            self.post(
                "applications/LN-2026-1048/decision/",
                {"decision": "Approved", "note": "Not authorized."},
            ).status_code,
            403,
        )
        self.assertEqual(self.post("roles/", {}).status_code, 403)

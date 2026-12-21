from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework.test import APIClient

from .models import Membership, SalesLead


class SalesPortalTests(TestCase):
    def setUp(self):
        cache.clear()
        self.api = APIClient()
        self.api.get("/")
        response = self.api.post("/api/v1/auth/demo/", {}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        self.use(response)
        response = self.post("workspace/role/", {"role": "Sales Officer"})
        self.assertEqual(response.status_code, 200, response.content)
        self.sales_actor = self.use(response)["me"]["id"]

    def use(self, response):
        self.api.credentials(HTTP_AUTHORIZATION="Bearer " + response.json()["access"])
        return response.json()["data"]

    def post(self, path, body):
        return self.api.post("/api/v1/" + path, body, format="json")

    def lead(self):
        response = self.post(
            "sales/leads/",
            {
                "name": "Auto Loan Prospect",
                "mobile": "9876543210",
                "email": "prospect@example.test",
                "date_of_birth": "1994-06-15",
                "pan_number": "ABCDE1234F",
                "aadhaar_last4": "1234",
                "address": "Pune, Maharashtra",
                "employment_type": "Salaried",
                "employer": "Example Services",
                "monthly_income": "200000",
                "employment_duration_months": 48,
                "existing_obligations": "5000",
                "vehicle_type": "new_car",
                "vehicle_condition": "new",
                "manufacturer": "Example Motors",
                "vehicle_model": "Roadster",
                "variant": "Base",
                "on_road_price": "1000000",
                "requested_amount": "700000",
                "down_payment": "300000",
                "requested_tenure_months": 60,
                "status": "interested",
            },
        )
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def test_lead_conversion_uses_shared_application_and_uploads_pending_documents(self):
        lead = self.lead()
        self.assertEqual(lead["pan_number"], "******234F")
        dashboard = self.api.get("/api/v1/sales/dashboard/").json()
        product = dashboard["products"][0]
        screen = self.post(
            f"sales/leads/{lead['id']}/prescreen/",
            {"product": product["id"], "amount": 700000, "tenure": 60},
        )
        self.assertEqual(screen.status_code, 200, screen.content)
        self.assertTrue(screen.json()["preliminary_only"])
        self.assertEqual(screen.json()["assessment"], "Eligible")

        response = self.post(
            f"sales/leads/{lead['id']}/convert/",
            {"product": product["id"], "amount": 700000, "tenure": 60},
        )
        self.assertEqual(response.status_code, 201, response.content)
        reference = response.json()["reference"]
        rows = self.api.get("/api/v1/applications/").json()["results"]
        self.assertTrue(any(row["id"] == reference for row in rows))
        converted = next(row for row in rows if row["id"] == reference)
        self.assertEqual(converted["personalDetails"]["panLast4"], "234F")
        self.assertNotIn("panNumber", converted["personalDetails"])

        document = SimpleUploadedFile(
            "pan.pdf", b"%PDF-1.4\ncustomer evidence", content_type="application/pdf"
        )
        uploaded = self.api.post(
            "/api/v1/documents/",
            {"app": reference, "category": "PAN", "file": document},
            format="multipart",
        )
        self.assertEqual(uploaded.status_code, 201, uploaded.content)
        doc = next(item for item in uploaded.json()["data"]["documents"] if item["app"] == reference)
        self.assertEqual(doc["status"], "Pending review")
        disallowed_outcome = self.post(
            f"documents/{doc['id']}/review/",
            {"status": "Verified", "note": "Must remain unauthorized."},
        )
        self.assertEqual(disallowed_outcome.status_code, 400)

        verified = self.post(
            f"documents/{doc['id']}/review/",
            {"status": "Sales verified", "note": "Identity and document readability confirmed."},
        )
        self.assertEqual(verified.status_code, 200, verified.content)
        reviewed = next(
            item for item in verified.json()["data"]["documents"]
            if item["id"] == doc["id"]
        )
        self.assertEqual(reviewed["status"], "Sales verified")

        updated_lead = self.api.get(f"/api/v1/sales/leads/{lead['id']}/").json()
        self.assertEqual(updated_lead["status"], "converted")
        self.assertEqual(updated_lead["application_reference"], reference)

    def test_new_lead_can_be_screened_and_submitted_with_a_valid_vehicle_price(self):
        lead = self.lead()
        SalesLead.objects.filter(pk=lead["id"]).update(
            status="new",
            on_road_price=0,
        )
        product = self.api.get("/api/v1/sales/dashboard/").json()["products"][0]
        base_payload = {
            "product": product["id"],
            "amount": 700000,
            "tenure": 60,
        }

        missing_price = self.post(
            f"sales/leads/{lead['id']}/prescreen/",
            base_payload,
        )
        self.assertEqual(missing_price.status_code, 400, missing_price.content)
        self.assertIn("on-road price", missing_price.json()["error"])

        screen = self.post(
            f"sales/leads/{lead['id']}/prescreen/",
            {**base_payload, "on_road_price": 1000000},
        )
        self.assertEqual(screen.status_code, 200, screen.content)
        self.assertEqual(screen.json()["assessment"], "Eligible")
        self.assertEqual(screen.json()["ltv_percent"], "70.00")

        submitted = self.post(
            f"sales/leads/{lead['id']}/convert/",
            {**base_payload, "on_road_price": 1000000},
        )
        self.assertEqual(submitted.status_code, 201, submitted.content)
        reference = submitted.json()["reference"]
        application = next(
            item
            for item in self.api.get("/api/v1/workspace/").json()["data"]["applications"]
            if item["id"] == reference
        )
        self.assertEqual(application["vehicleDetails"]["onRoadPrice"], "1000000.00")

        loan_officer = self.post("workspace/role/", {"role": "Loan Officer"})
        self.assertEqual(loan_officer.status_code, 200, loan_officer.content)
        data = self.use(loan_officer)
        self.assertTrue(any(item["id"] == reference for item in data["applications"]))

    def test_not_interested_lead_cannot_be_submitted(self):
        lead = self.lead()
        SalesLead.objects.filter(pk=lead["id"]).update(status="not_interested")
        product = self.api.get("/api/v1/sales/dashboard/").json()["products"][0]

        response = self.post(
            f"sales/leads/{lead['id']}/convert/",
            {
                "product": product["id"],
                "amount": 700000,
                "tenure": 60,
                "on_road_price": 1000000,
            },
        )

        self.assertEqual(response.status_code, 409, response.content)
        self.assertFalse(
            SalesLead.objects.get(pk=lead["id"]).application_reference
        )

    def test_same_branch_sales_officer_can_verify_application_documents(self):
        membership = Membership.objects.select_related("workspace").get(
            actor=self.sales_actor, workspace__demo=True
        )
        workspace = membership.workspace
        sales_profile = next(
            profile
            for profile in workspace.data["profiles"]
            if profile["id"] == self.sales_actor
        )
        sales_profile["branch"] = "Guntur"
        workspace.save(update_fields=["data"])

        lead = self.lead()
        product = self.api.get("/api/v1/sales/dashboard/").json()["products"][0]
        converted = self.post(
            f"sales/leads/{lead['id']}/convert/",
            {"product": product["id"], "amount": 700000, "tenure": 60},
        )
        self.assertEqual(converted.status_code, 201, converted.content)
        reference = converted.json()["reference"]
        workspace.refresh_from_db(fields=["data"])
        application = next(
            item
            for item in workspace.data["applications"]
            if item["id"] == reference
        )
        self.assertEqual(application["branch"], "Guntur")

        uploaded = self.api.post(
            "/api/v1/documents/",
            {
                "app": reference,
                "category": "PAN",
                "file": SimpleUploadedFile(
                    "pan.pdf", b"%PDF-1.4\ncustomer evidence",
                    content_type="application/pdf",
                ),
            },
            format="multipart",
        )
        self.assertEqual(uploaded.status_code, 201, uploaded.content)
        document = next(
            item
            for item in uploaded.json()["data"]["documents"]
            if item["app"] == reference
        )

        workspace.refresh_from_db(fields=["data"])
        application = next(
            item
            for item in workspace.data["applications"]
            if item["id"] == reference
        )
        origin_profile = dict(
            sales_profile,
            id="another-sales-officer",
            name="Other Sales Officer",
        )
        workspace.data["profiles"].append(origin_profile)
        application["branch"] = "Hyderabad"
        application["salesOfficer"] = ""
        application["salesLeadId"] = "999999999"
        workspace.save(update_fields=["data"])
        SalesLead.objects.filter(
            workspace=workspace, application_reference=reference
        ).update(sales_officer="another-sales-officer")

        reviewed = self.post(
            f"documents/{document['id']}/review/",
            {"status": "Sales verified", "note": "Document details confirmed."},
        )

        self.assertEqual(reviewed.status_code, 200, reviewed.content)

    def test_sales_role_cannot_make_credit_or_disbursement_decisions(self):
        existing = self.api.get("/api/v1/workspace/").json()["data"]
        self.assertTrue(existing["applications"], "Existing customer applications should be visible.")
        dashboard = self.api.get("/api/v1/sales/dashboard/").json()
        self.assertTrue(dashboard["applications"], "Sales dashboard should include customer applications.")
        denied = self.post(
            "applications/LN-2026-1048/decision/",
            {"decision": "Approved", "amount": 100000, "rate": 8, "tenure": 60, "note": "No."},
        )
        self.assertEqual(denied.status_code, 403)
        denied = self.api.get("/api/v1/auto-loans/applications/")
        self.assertEqual(denied.status_code, 403)
        denied = self.api.get("/api/v1/sales/reports/leads/?format_file=exe")
        self.assertEqual(denied.status_code, 400)

    def test_loan_officer_sees_submitted_application_but_cannot_access_sales_leads(self):
        lead = self.lead()
        product = self.api.get("/api/v1/sales/dashboard/").json()["products"][0]
        converted = self.post(
            f"sales/leads/{lead['id']}/convert/",
            {"product": product["id"], "amount": 700000, "tenure": 60},
        )
        self.assertEqual(converted.status_code, 201, converted.content)
        reference = converted.json()["reference"]

        response = self.post("workspace/role/", {"role": "Loan Officer"})
        self.assertEqual(response.status_code, 200, response.content)
        data = self.use(response)
        self.assertTrue(any(app["id"] == reference for app in data["applications"]))
        self.assertEqual(self.api.get("/api/v1/sales/leads/").status_code, 403)

    def test_target_and_report_endpoints_are_scoped_to_sales_role(self):
        saved = self.post(
            "sales/targets/",
            {
                "daily_target": 4,
                "weekly_target": 20,
                "monthly_target": 80,
                "monthly_amount_target": 25000000,
            },
        )
        self.assertEqual(saved.status_code, 200, saved.content)
        report = self.api.get("/api/v1/sales/reports/leads/?format_file=xlsx")
        self.assertEqual(report.status_code, 200)
        report_bytes = b"".join(report.streaming_content)
        self.assertTrue(report_bytes)
        self.assertIn(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            report["Content-Type"],
        )

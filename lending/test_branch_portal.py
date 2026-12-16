import os
from datetime import date, timedelta
from io import BytesIO
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase
from openpyxl import load_workbook
from rest_framework.test import APIClient

from .models import (
    AutoLoanApplication,
    AutoLoanProduct,
    AutoVehicle,
    Branch,
    DisbursementApproval,
    GeoCity,
    GeoDistrict,
    GeoState,
    LoanDisbursement,
    SalesLead,
    Workspace,
)


class BranchPortalTests(TestCase):
    def setUp(self):
        cache.clear()
        self.api = APIClient()
        self.api.get("/")
        demo = self.api.post("/api/v1/auth/demo/", {}, format="json")
        self.assertEqual(demo.status_code, 200, demo.content)
        self.api.credentials(
            HTTP_AUTHORIZATION="Bearer " + demo.json()["access"]
        )

    def role(self, role):
        response = self.api.post(
            "/api/v1/workspace/role/",
            {"role": role},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.api.credentials(
            HTTP_AUTHORIZATION="Bearer " + response.json()["access"]
        )
        return response.json()["data"]

    def test_branch_manager_dashboard_and_scoped_apis(self):
        data = self.role("Branch Manager")
        self.assertEqual(data["role"], "Branch Manager")
        dashboard = self.api.get("/api/v1/branch/dashboard/")
        self.assertEqual(dashboard.status_code, 200, dashboard.content)
        self.assertIn("branch", dashboard.json())
        self.assertIn("metrics", dashboard.json())

        employees = self.api.get("/api/v1/branch/employees/")
        self.assertEqual(employees.status_code, 200, employees.content)
        applications = self.api.get("/api/v1/branch/applications/")
        self.assertEqual(applications.status_code, 200, applications.content)
        self.assertGreater(applications.json()["count"], 0)

    def test_dashboard_filters_only_include_assigned_branch_applications(self):
        data = self.role("Branch Manager")
        workspace = Workspace.objects.filter(demo=True).first()
        branch = data["me"]["branch"]
        profiles = workspace.data["profiles"]
        branch_customer = next(
            profile
            for profile in profiles
            if profile["role"] == "Customer" and profile["branch"] == branch
        )
        other_customer = next(
            profile
            for profile in profiles
            if profile["role"] == "Customer" and profile["branch"] != branch
        )
        product = AutoLoanProduct.objects.create(
            workspace=workspace,
            code="branch-dashboard-filter",
            name="Branch Dashboard Filter Loan",
            product_type="new_car",
            minimum_amount=100000,
            maximum_amount=2000000,
            interest_rate=9,
            minimum_tenure_months=12,
            maximum_tenure_months=84,
        )
        branch_vehicle = AutoVehicle.objects.create(
            workspace=workspace,
            owner=branch_customer["id"],
            category="new_car",
            manufacturer="Test Motors",
            model="Branch Vehicle",
            manufacturing_year=2025,
            condition="new",
            fuel_type="petrol",
            on_road_price=1000000,
            invoice_value=950000,
        )
        other_vehicle = AutoVehicle.objects.create(
            workspace=workspace,
            owner=other_customer["id"],
            category="new_car",
            manufacturer="Test Motors",
            model="Other Branch Vehicle",
            manufacturing_year=2025,
            condition="new",
            fuel_type="petrol",
            on_road_price=1000000,
            invoice_value=950000,
        )
        officer_id = "branch-dashboard-filter-officer"
        visible = AutoLoanApplication.objects.create(
            workspace=workspace,
            product=product,
            vehicle=branch_vehicle,
            owner=branch_customer["id"],
            branch=branch,
            assigned_officer=officer_id,
            employment_type="salaried",
            monthly_net_income=80000,
            requested_amount=750000,
            requested_tenure_months=60,
            down_payment=250000,
        )
        hidden = AutoLoanApplication.objects.create(
            workspace=workspace,
            product=product,
            vehicle=other_vehicle,
            owner=other_customer["id"],
            branch=other_customer["branch"],
            assigned_officer=officer_id,
            employment_type="salaried",
            monthly_net_income=80000,
            requested_amount=750000,
            requested_tenure_months=60,
            down_payment=250000,
        )

        response = self.api.get(
            "/api/v1/branch/dashboard/",
            {
                "period": "30d",
                "status": "Submitted",
                "employee": officer_id,
            },
        )

        self.assertEqual(response.status_code, 200, response.content)
        analytics = response.json()["analytics"]
        self.assertEqual(analytics["kpis"]["applications_received"], 1)
        self.assertEqual(analytics["kpis"]["pending_verification"], 1)
        self.assertEqual(
            [row["id"] for row in analytics["recent_applications"]],
            [visible.application_number],
        )
        report = self.api.get(
            "/api/v1/branch/reports/",
            {
                "format_file": "xlsx",
                "period": "30d",
                "status": "Submitted",
                "employee": officer_id,
            },
        )
        self.assertEqual(report.status_code, 200)
        report_content = b"".join(report.streaming_content)
        report_values = list(
            load_workbook(BytesIO(report_content), read_only=True).active.values
        )
        report_references = {row[0] for row in report_values[3:]}
        self.assertIn(visible.application_number, report_references)
        self.assertNotIn(hidden.application_number, report_references)

        invalid_range = self.api.get(
            "/api/v1/branch/dashboard/",
            {
                "period": "custom",
                "start": date.today().isoformat(),
                "end": (date.today() - timedelta(days=1)).isoformat(),
            },
        )
        self.assertEqual(invalid_range.status_code, 400)

    def test_only_finance_can_execute_after_branch_approval(self):
        branch_data = self.role("Branch Manager")
        workspace = Workspace.objects.filter(demo=True).first()
        case = LoanDisbursement.objects.create(
            workspace=workspace,
            application_reference="LN-EXECUTION-AUTH",
            branch=branch_data["me"]["branch"],
            owner=branch_data["me"]["id"],
            status="approved",
            approved_amount=100000,
            final_disbursement_amount=100000,
            approval_reference="DAPR-EXECUTION-AUTH",
        )
        branch_execution = self.api.post(
            f"/api/v1/branch/disbursements/cases/{case.pk}/execute/",
            {},
            format="json",
        )
        self.assertEqual(branch_execution.status_code, 403, branch_execution.content)

        self.role("Finance Manager")
        finance_execution = self.api.post(
            f"/api/v1/finance/disbursements/{case.pk}/execute/",
            {},
            format="json",
        )
        self.assertEqual(finance_execution.status_code, 409, finance_execution.content)

        DisbursementApproval.objects.create(
            case=case,
            actor=branch_data["me"]["id"],
            role="Branch Manager",
            decision="approved",
            amount=case.approved_amount,
            reference=case.approval_reference,
            remarks="Branch approval recorded for test.",
        )
        with patch.dict(os.environ, {"DISBURSEMENT_TEST_MODE": "true"}):
            approved_execution = self.api.post(
                f"/api/v1/finance/disbursements/{case.pk}/execute/",
                {},
                format="json",
            )
        self.assertEqual(approved_execution.status_code, 503)
        self.assertEqual(approved_execution.json()["status"], "sandbox_blocked")

    def test_assigned_directory_branch_details_are_used_by_dashboard_and_profile(self):
        data = self.role("Branch Manager")
        workspace = Workspace.objects.filter(demo=True).first()
        manager = next(
            profile
            for profile in workspace.data["profiles"]
            if profile["id"] == data["me"]["id"]
        )
        state = GeoState.objects.get(code="AP")
        district = GeoDistrict.objects.get(state=state, name="East Godavari")
        city = GeoCity.objects.get(district=district, name="Rajamahendravaram")
        branch = Branch.objects.create(
            workspace=workspace,
            external_id="TEST-ASSIGNED-BRANCH",
            dedupe_key="b" * 64,
            branch_name="Varun Rajamahendravaram",
            branch_code="VRM-01",
            outlet_type="Showroom",
            state=state.name,
            district=district.name,
            city=city.name,
            state_geo=state,
            district_geo=district,
            city_geo=city,
            address="Official outlet address",
            contact_number="9876543210",
            branch_manager=manager["id"],
            operational_status="Active",
            verified=True,
        )
        manager["branch"] = branch.branch_name
        manager["branchDirectoryId"] = branch.pk
        workspace.save(update_fields=["data"])

        dashboard = self.api.get("/api/v1/branch/dashboard/")
        self.assertEqual(dashboard.status_code, 200, dashboard.content)
        self.assertEqual(dashboard.json()["branch"]["code"], "VRM-01")
        self.assertEqual(dashboard.json()["branch"]["district"], "East Godavari")
        self.assertEqual(dashboard.json()["branch"]["city"], "Rajamahendravaram")
        self.assertEqual(
            dashboard.json()["branch"]["contactNumber"],
            "9876543210",
        )

        profile = self.api.get("/api/v1/branch/profile/")
        self.assertEqual(profile.status_code, 200, profile.content)
        self.assertEqual(profile.json()["count"], 1)
        self.assertEqual(profile.json()["results"][0]["id"], branch.pk)
        self.assertEqual(
            profile.json()["results"][0]["manager_contact_number"],
            manager.get("mobile", ""),
        )

    def test_employee_management_includes_workflow_roles_across_branches(self):
        data = self.role("Branch Manager")
        workspace = Workspace.objects.filter(demo=True).first()
        branch = data["me"]["branch"]
        roles = (
            "Sales Officer",
            "Loan Officer",
            "Credit Manager",
            "Finance Manager",
            "Collection Manager",
        )
        for index, role in enumerate(roles):
            workspace.data["profiles"].append(
                {
                    "id": f"branch-employee-{index}",
                    "name": f"Branch Employee {index}",
                    "email": f"branch-employee-{index}@example.test",
                    "employeeId": f"EMP-{index}",
                    "role": role,
                    "department": role,
                    "mobile": f"900000000{index}",
                    "branch": branch,
                    "active": True,
                    "joiningDate": "2026-01-15",
                    "reportingManager": "Branch Manager",
                }
            )
        workspace.data["profiles"].append(
            {
                "id": "other-branch-employee",
                "name": "Other Branch Employee",
                "role": "Loan Officer",
                "branch": "Another Branch",
                "active": True,
            }
        )
        workspace.save(update_fields=["data"])

        response = self.api.get("/api/v1/branch/employees/")
        self.assertEqual(response.status_code, 200, response.content)
        employees = response.json()["results"]
        visible_roles = {employee["role"] for employee in employees}
        self.assertTrue(set(roles).issubset(visible_roles))
        self.assertIn("other-branch-employee", {employee["id"] for employee in employees})
        self.assertNotIn(
            "Administrator",
            visible_roles,
        )
        sales_employee = next(
            employee for employee in employees if employee["id"] == "branch-employee-0"
        )
        self.assertEqual(sales_employee["mobile"], "9000000000")
        self.assertEqual(sales_employee["joining_date"], "2026-01-15")
        self.assertEqual(sales_employee["reporting_manager"], "Branch Manager")

    def test_branch_manager_registration_assigns_primary_branch(self):
        response = self.api.post(
            "/api/v1/auth/register/",
            {
                "name": "Branch Manager",
                "email": "branch-manager@example.test",
                "password": "Violet!Harbor2026x",
                "confirm_password": "Violet!Harbor2026x",
                "role": "branch_manager",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(
            response.json()["data"]["me"]["branch"],
            "Hyderabad",
        )

    @patch("lending.authentication.access.default_branch", return_value="")
    def test_branch_manager_registration_does_not_require_active_branch(
        self, _default_branch
    ):
        response = self.api.post(
            "/api/v1/auth/register/",
            {
                "name": "Unassigned Branch Manager",
                "email": "unassigned-manager@example.test",
                "password": "Violet!Harbor2026x",
                "confirm_password": "Violet!Harbor2026x",
                "role": "branch_manager",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["data"]["me"]["branch"], "")

    def test_unassigned_branch_manager_is_repaired_on_first_branch_request(self):
        self.role("Branch Manager")
        workspace = Workspace.objects.filter(demo=True).first()
        manager = next(
            profile
            for profile in workspace.data["profiles"]
            if profile["role"] == "Branch Manager"
        )
        manager["branch"] = ""
        workspace.save(update_fields=["data"])

        response = self.api.get("/api/v1/branch/dashboard/")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["branch"]["name"], "Hyderabad")
        workspace.refresh_from_db()
        repaired = next(
            profile
            for profile in workspace.data["profiles"]
            if profile["role"] == "Branch Manager"
        )
        self.assertEqual(repaired["branch"], "Hyderabad")

    def test_existing_demo_branch_manager_can_open_renamed_hyderabad_branch(self):
        workspace = Workspace.objects.filter(demo=True).first()
        renamed_to_legacy = {
            "Hyderabad": "Mumbai Central",
            "Guntur": "Pune City",
            "Bangalore": "Ahmedabad West",
        }
        for branch in workspace.data["branches"]:
            branch["name"] = renamed_to_legacy.get(
                branch["name"], branch["name"]
            )
        for collection in ("profiles", "applications"):
            for item in workspace.data.get(collection, []):
                item["branch"] = renamed_to_legacy.get(
                    item.get("branch"), item.get("branch", "")
                )
        workspace.data["policy"]["branch"] = "Mumbai Central"
        workspace.save(update_fields=["data"])

        switched = self.api.post(
            "/api/v1/workspace/role/",
            {"role": "Branch Manager", "branch": "Hyderabad"},
            format="json",
        )
        self.assertEqual(switched.status_code, 200, switched.content)
        self.assertEqual(switched.json()["data"]["me"]["branch"], "Hyderabad")
        self.api.credentials(
            HTTP_AUTHORIZATION="Bearer " + switched.json()["access"]
        )
        dashboard = self.api.get("/api/v1/branch/dashboard/")
        self.assertEqual(dashboard.status_code, 200, dashboard.content)
        self.assertEqual(dashboard.json()["branch"]["name"], "Hyderabad")

    def test_relational_customer_applications_are_visible_only_in_their_branch(self):
        data = self.role("Branch Manager")
        workspace = Workspace.objects.filter(demo=True).first()
        branch = data["me"]["branch"]
        profiles = workspace.data["profiles"]
        branch_customer = next(
            profile
            for profile in profiles
            if profile["role"] == "Customer" and profile["branch"] == branch
        )
        other_customer = next(
            profile
            for profile in profiles
            if profile["role"] == "Customer" and profile["branch"] != branch
        )
        product = AutoLoanProduct.objects.create(
            workspace=workspace,
            code="branch-test-auto",
            name="Branch Test Auto Loan",
            product_type="new_car",
            minimum_amount=100000,
            maximum_amount=2000000,
            interest_rate=9,
            minimum_tenure_months=12,
            maximum_tenure_months=84,
        )
        vehicle = AutoVehicle.objects.create(
            workspace=workspace,
            owner=branch_customer["id"],
            category="new_car",
            manufacturer="Test Motors",
            model="Test Model",
            manufacturing_year=2025,
            condition="new",
            fuel_type="petrol",
            on_road_price=1000000,
            invoice_value=950000,
        )
        visible = AutoLoanApplication.objects.create(
            workspace=workspace,
            product=product,
            vehicle=vehicle,
            owner=branch_customer["id"],
            branch=branch,
            employment_type="salaried",
            monthly_net_income=80000,
            requested_amount=750000,
            requested_tenure_months=60,
            down_payment=250000,
        )
        hidden = AutoLoanApplication.objects.create(
            workspace=workspace,
            product=product,
            vehicle=vehicle,
            owner=other_customer["id"],
            branch=other_customer["branch"],
            employment_type="salaried",
            monthly_net_income=80000,
            requested_amount=750000,
            requested_tenure_months=60,
            down_payment=250000,
        )
        assigned_elsewhere = AutoLoanApplication.objects.create(
            workspace=workspace,
            product=product,
            vehicle=vehicle,
            owner=branch_customer["id"],
            branch=other_customer["branch"],
            employment_type="salaried",
            monthly_net_income=80000,
            requested_amount=750000,
            requested_tenure_months=60,
            down_payment=250000,
        )

        applications = self.api.get("/api/v1/branch/applications/")
        self.assertEqual(applications.status_code, 200, applications.content)
        references = {row["id"] for row in applications.json()["results"]}
        self.assertIn(visible.application_number, references)
        self.assertNotIn(hidden.application_number, references)
        self.assertNotIn(assigned_elsewhere.application_number, references)

        dashboard = self.api.get("/api/v1/branch/dashboard/")
        self.assertEqual(dashboard.status_code, 200, dashboard.content)
        self.assertGreater(dashboard.json()["metrics"]["total_applications"], 0)

    def test_branch_portal_aggregates_customer_sales_and_finance_data(self):
        data = self.role("Branch Manager")
        workspace = Workspace.objects.filter(demo=True).first()
        branch = data["me"]["branch"]
        profiles = workspace.data["profiles"]
        customer = next(
            profile
            for profile in profiles
            if profile["role"] == "Customer" and profile["branch"] == branch
        )
        sales_officer = next(
            profile
            for profile in profiles
            if profile["role"] == "Sales Officer"
        )
        sales_officer["branch"] = branch
        workspace.save(update_fields=["data"])
        lead = SalesLead.objects.create(
            workspace=workspace,
            sales_officer=sales_officer["id"],
            name="Branch Test Customer",
            mobile="9876543210",
            vehicle_type="new_car",
        )
        application = next(
            app
            for app in workspace.data["applications"]
            if app.get("owner") == customer["id"]
        )
        workspace.data["finance"]["disbursements"].append({
            "id": "DSB-BRANCH-TEST",
            "loan": application["id"],
            "owner": customer["id"],
            "amount": application["amount"],
            "reference": "BANK-BRANCH-TEST",
            "settledOn": "2026-11-25",
        })
        workspace.data["payments"].append({
            "id": "TXN-BRANCH-TEST",
            "app": application["id"],
            "owner": customer["id"],
            "amount": 1250,
            "date": "2026-11-25T10:00:00+00:00",
            "method": "Bank transfer",
            "status": "Successful",
        })
        workspace.save(update_fields=["data"])

        customers = self.api.get("/api/v1/branch/customers/")
        self.assertEqual(customers.status_code, 200, customers.content)
        self.assertIn(customer["id"], {row["id"] for row in customers.json()["results"]})

        sales = self.api.get("/api/v1/branch/sales-performance/")
        self.assertEqual(sales.status_code, 200, sales.content)
        self.assertIn(lead.id, {row["id"] for row in sales.json()["leads"]})

        disbursements = self.api.get("/api/v1/branch/disbursements/")
        self.assertEqual(disbursements.status_code, 200, disbursements.content)
        self.assertIn(
            application["id"],
            {
                row["application_reference"]
                for row in disbursements.json()["results"]
            },
        )

        activity = self.api.get("/api/v1/branch/finance-activity/")
        self.assertEqual(activity.status_code, 200, activity.content)
        self.assertIn(
            "TXN-BRANCH-TEST",
            {row["reference"] for row in activity.json()["results"]},
        )
        collections = self.api.get("/api/v1/branch/collections/")
        self.assertEqual(collections.status_code, 200, collections.content)
        self.assertGreaterEqual(
            float(collections.json()["emi_collected"]),
            1250,
        )

    def test_branch_manager_cannot_modify_credit_or_disbursement(self):
        self.role("Branch Manager")
        denied = self.api.post(
            "/api/v1/applications/LN-2026-1048/decision/",
            {
                "decision": "Approved",
                "amount": 100000,
                "rate": 8,
                "tenure": 60,
                "note": "Branch unauthorized.",
            },
            format="json",
        )
        self.assertEqual(denied.status_code, 403)
        denied = self.api.post(
            "/api/v1/applications/LN-2026-1048/disburse/",
            {
                "bankReference": "BRANCH-TEST-001",
                "settledOn": "2026-11-25",
                "fundsTransferred": True,
            },
            format="json",
        )
        self.assertEqual(denied.status_code, 403)

    def test_branch_target_and_escalation_are_scoped(self):
        self.role("Branch Manager")
        target = self.api.post(
            "/api/v1/branch/targets/",
            {
                "period": "monthly",
                "period_start": "2026-11-01",
                "daily_application_target": 10,
                "monthly_application_target": 200,
                "monthly_disbursement_target": "5000000",
                "monthly_sales_target": "25000000",
                "monthly_collection_target": "18000000",
                "monthly_recovery_target": "90",
            },
            format="json",
        )
        self.assertEqual(target.status_code, 201, target.content)
        escalation = self.api.post(
            "/api/v1/branch/escalations/",
            {
                "category": "credit",
                "reference": "LN-2026-1048",
                "reason": "Credit assessment remains delayed.",
                "assigned_to": "Regional Manager",
            },
            format="json",
        )
        self.assertEqual(escalation.status_code, 201, escalation.content)
        escalations = self.api.get("/api/v1/branch/escalations/")
        self.assertEqual(escalations.status_code, 200, escalations.content)
        self.assertGreaterEqual(escalations.json()["count"], 1)

    def test_branch_report_export(self):
        self.role("Branch Manager")
        report = self.api.get(
            "/api/v1/branch/reports/?format_file=xlsx"
        )
        self.assertEqual(report.status_code, 200)
        self.assertIn(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            report["Content-Type"],
        )

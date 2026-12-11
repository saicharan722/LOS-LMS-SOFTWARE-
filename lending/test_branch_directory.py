import csv
import tempfile
from pathlib import Path

from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from rest_framework.test import APIClient

from .models import (
    Branch,
    BranchDirectoryImport,
    GeoCity,
    GeoDistrict,
    GeoState,
    Workspace,
)


class BranchDirectoryTests(TestCase):
    def setUp(self):
        cache.clear()
        self.api = APIClient()
        self.api.get("/")
        demo = self.api.post("/api/v1/auth/demo/", {}, format="json")
        self.assertEqual(demo.status_code, 200, demo.content)
        self.api.credentials(HTTP_AUTHORIZATION="Bearer " + demo.json()["access"])

    def role(self, role):
        response = self.api.post(
            "/api/v1/workspace/role/", {"role": role}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.api.credentials(HTTP_AUTHORIZATION="Bearer " + response.json()["access"])
        return response.json()["data"]

    def create_branch(self, name, state, city, address):
        return self.api.post(
            "/api/v1/admin/branches/",
            {
                "branch_name": name,
                "outlet_type": "Showroom",
                "state": state,
                "city": city,
                "address": address,
            },
            format="json",
        )

    def test_admin_directory_search_and_state_filter_use_database_records(self):
        self.role("Administrator")
        for values in (
            ("Varun Vijayawada", "Andhra Pradesh", "Vijayawada", "MG Road"),
            ("Varun Hyderabad", "Telangana", "Hyderabad", "Banjara Hills"),
        ):
            response = self.create_branch(*values)
            self.assertEqual(response.status_code, 201, response.content)

        response = self.api.get(
            "/api/v1/branches/?state=Telangana&search=Hyderabad&page_size=1"
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["count"], 1)
        self.assertEqual(response.json()["results"][0]["branch_name"], "Varun Hyderabad")
        self.assertEqual(response.json()["results"][0]["state"], "Telangana")

    def test_priority_geography_endpoints_keep_district_and_city_relationships(self):
        self.assertEqual(
            GeoDistrict.objects.filter(state__code="AP", priority=True).count(),
            10,
        )
        self.assertEqual(
            GeoDistrict.objects.filter(state__code="TG", priority=True).count(),
            10,
        )
        states = self.api.get("/api/v1/locations/states/")
        self.assertEqual(states.status_code, 200, states.content)
        state = next(
            row for row in states.json()["results"]
            if row["state"] == "Andhra Pradesh"
        )
        districts = self.api.get(
            f"/api/v1/locations/districts/?state_id={state['state_id']}"
        )
        self.assertEqual(districts.status_code, 200, districts.content)
        self.assertEqual(districts.json()["count"], 10)
        district = next(
            row for row in districts.json()["results"]
            if row["district"] == "East Godavari"
        )
        cities = self.api.get(
            f"/api/v1/locations/cities/?district_id={district['district_id']}"
        )
        self.assertEqual(cities.status_code, 200, cities.content)
        self.assertEqual(
            {row["city"] for row in cities.json()["results"]},
            {"Rajamahendravaram", "Kovvur"},
        )
        self.assertFalse(
            any(row["city"] == "Hyderabad" for row in cities.json()["results"])
        )

    def test_branch_location_ids_validate_hierarchy_and_filter_verified_records(self):
        self.role("Administrator")
        ap = GeoState.objects.get(code="AP")
        east_godavari = GeoDistrict.objects.get(state=ap, name="East Godavari")
        rajamahendravaram = GeoCity.objects.get(
            district=east_godavari, name="Rajamahendravaram"
        )
        branch = self.api.post(
            "/api/v1/admin/branches/",
            {
                "branch_name": "Varun Rajamahendravaram",
                "outlet_type": "Showroom",
                "state_id": ap.pk,
                "district_id": east_godavari.pk,
                "city_id": rajamahendravaram.pk,
                "address": "Official address",
            },
            format="json",
        )
        self.assertEqual(branch.status_code, 201, branch.content)
        branch_id = branch.json()["result"]["id"]
        record = Branch.objects.get(pk=branch_id)
        self.assertEqual(record.state_geo_id, ap.pk)
        self.assertEqual(record.district_geo_id, east_godavari.pk)
        self.assertEqual(record.city_geo_id, rajamahendravaram.pk)

        invalid = self.api.post(
            "/api/v1/admin/branches/",
            {
                "branch_name": "Invalid Geography Outlet",
                "outlet_type": "Showroom",
                "state_id": ap.pk,
                "district_id": GeoDistrict.objects.get(
                    state__code="TG", name="Hyderabad"
                ).pk,
                "address": "Test address",
            },
            format="json",
        )
        self.assertEqual(invalid.status_code, 400, invalid.content)

        verified = self.api.put(
            f"/api/v1/admin/branches/{branch_id}/",
            {"verified": True},
            format="json",
        )
        self.assertEqual(verified.status_code, 200, verified.content)
        filtered = self.api.get(
            f"/api/v1/branches/?state_id={ap.pk}&district_id={east_godavari.pk}"
            f"&city_id={rajamahendravaram.pk}&verified=true"
        )
        self.assertEqual(filtered.status_code, 200, filtered.content)
        self.assertEqual(
            [row["id"] for row in filtered.json()["results"]],
            [branch_id],
        )
        dashboard = self.api.get(
            f"/api/v1/branches/dashboard/?state_id={ap.pk}"
            f"&district_id={east_godavari.pk}&city_id={rajamahendravaram.pk}"
        )
        self.assertEqual(dashboard.status_code, 200, dashboard.content)
        self.assertEqual(dashboard.json()["total_outlets"], 1)
        self.assertEqual(
            dashboard.json()["district_distribution"][0]["district"],
            "East Godavari",
        )
        managers = self.api.get("/api/v1/branches/managers/")
        self.assertEqual(managers.status_code, 200, managers.content)
        manager = managers.json()["results"][0]
        assignment = self.api.post(
            f"/api/v1/admin/branches/{branch_id}/assign-manager/",
            {"branch_manager": manager["id"]},
            format="json",
        )
        self.assertEqual(assignment.status_code, 200, assignment.content)
        self.assertEqual(
            assignment.json()["result"]["branch_manager"],
            manager["id"],
        )

    def test_branch_manager_directory_is_limited_to_assigned_branch(self):
        self.role("Administrator")
        branches = []
        for values in (
            ("Pune City", "Karnataka", "Pune", "Pune address"),
            ("Hyderabad", "Telangana", "Hyderabad", "Hyd address"),
        ):
            created = self.create_branch(*values)
            self.assertEqual(created.status_code, 201, created.content)
            branch = created.json()["result"]
            verified = self.api.put(
                f"/api/v1/admin/branches/{branch['id']}/",
                {
                    "branch_name": branch["branch_name"],
                    "outlet_type": branch["outlet_type"],
                    "verified": True,
                },
                format="json",
            )
            self.assertEqual(verified.status_code, 200, verified.content)
            branches.append(branch)

        self.role("Branch Manager")
        response = self.api.get("/api/v1/branches/")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(
            {row["branch_name"] for row in response.json()["results"]},
            {"Pune City", "Hyderabad"},
        )
        other_branch = next(branch for branch in branches if branch["branch_name"] == "Hyderabad")
        employees = self.api.get(
            f"/api/v1/branches/{other_branch['id']}/employees/"
        )
        self.assertEqual(employees.status_code, 404)

    def test_import_command_preserves_manager_allocation_and_requires_explicit_approval(self):
        data = self.role("Administrator")
        workspace = Workspace.objects.filter(demo=True).first()
        branch = Branch.objects.create(
            workspace=workspace,
            external_id="OUTLET-1",
            dedupe_key="a" * 64,
            branch_name="Existing Outlet",
            outlet_type="Showroom",
            state="Andhra Pradesh",
            branch_manager="manager-1",
            operational_status="Active",
            verified=True,
        )
        csv_row = {
            "unique_outlet_id": "OUTLET-1",
            "outlet_name": "Updated Outlet",
            "outlet_type": "Showroom",
            "state": "Andhra Pradesh",
            "address": "Official address",
        }
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "outlets.csv"
            with path.open("w", encoding="utf-8-sig", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=csv_row.keys())
                writer.writeheader()
                writer.writerow(csv_row)

            with self.assertRaises(CommandError):
                call_command(
                    "import_varun_outlets",
                    file=str(path),
                    workspace=str(workspace.pk),
                    apply=True,
                )
            call_command(
                "import_varun_outlets",
                file=str(path),
                workspace=str(workspace.pk),
                apply=True,
                approved_by=data["me"]["id"],
            )

        branch.refresh_from_db()
        self.assertEqual(branch.branch_name, "Updated Outlet")
        self.assertEqual(branch.branch_manager, "manager-1")
        self.assertFalse(branch.verified)
        self.assertEqual(branch.operational_status, "Under Verification")
        self.assertEqual(BranchDirectoryImport.objects.filter(workspace=workspace).count(), 1)

    def test_import_rejects_duplicate_normalized_name_and_address(self):
        data = self.role("Administrator")
        workspace = Workspace.objects.filter(demo=True).first()
        rows = [
            {
                "unique_outlet_id": "OUTLET-1",
                "outlet_name": "Duplicate Outlet",
                "outlet_type": "Showroom",
                "state": "Telangana",
                "address": "Market Road",
            },
            {
                "unique_outlet_id": "OUTLET-2",
                "outlet_name": "  duplicate   outlet ",
                "outlet_type": "Workshop",
                "state": "Telangana",
                "address": "Market Road",
            },
        ]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "duplicates.csv"
            with path.open("w", encoding="utf-8-sig", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
                writer.writeheader()
                writer.writerows(rows)
            with self.assertRaises(CommandError):
                call_command(
                    "import_varun_outlets",
                    file=str(path),
                    workspace=str(workspace.pk),
                    approved_by=data["me"]["id"],
                    apply=True,
                )
        self.assertFalse(Branch.objects.filter(workspace=workspace).exists())

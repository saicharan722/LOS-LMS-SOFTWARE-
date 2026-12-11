import csv
import hashlib
import io
from hashlib import sha256
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Q, Sum
from rest_framework.response import Response
from rest_framework.views import APIView

from .. import access, domain
from ..geography import resolve_geography_fields
from ..models import (
    AutoDisbursement,
    AutoLoanAccount,
    AutoLoanApplication,
    AutoPayment,
    Branch,
    BranchDirectoryAudit,
    BranchDirectoryImport as BranchDirectoryImportBatch,
    Workspace,
)
from rest_framework.parsers import FormParser, MultiPartParser

ADMIN_ROLES = {"Administrator", "Super Administrator", "System Administrator"}
OUTLET_TYPES = {value for value, _ in Branch.OUTLET_TYPES}
OPERATIONAL_STATUSES = {value for value, _ in Branch.OPERATIONAL_STATUSES}


def identity(request, permission="dashboard.read"):
    workspace_id, actor = request.lending_identity
    workspace = Workspace.objects.get(pk=workspace_id)
    employee = access.authorize(workspace.data, actor, permission)
    role = access.template_role(workspace.data, employee)
    return workspace, employee, role, role in ADMIN_ROLES


def serialize(branch, include_internal=True, workspace=None):
    result = {
        "id": branch.pk,
        "external_id": branch.external_id,
        "branch_code": branch.branch_code,
        "branch_name": branch.branch_name,
        "outlet_type": branch.outlet_type,
        "state": branch.state_geo.name if branch.state_geo_id else branch.state,
        "district": (
            branch.district_geo.name if branch.district_geo_id else branch.district
        ),
        "city": branch.city_geo.name if branch.city_geo_id else branch.city,
        "state_id": branch.state_geo_id or "",
        "district_id": branch.district_geo_id or "",
        "city_id": branch.city_geo_id or "",
        "location": branch.location,
        "address": branch.address,
        "pincode": branch.pincode,
        "contact_number": branch.contact_number,
        "email": branch.email,
        "working_hours": branch.working_hours,
        "official_page_url": branch.official_page_url,
        "google_maps_url": branch.google_maps_url,
        "latitude": str(branch.latitude) if branch.latitude is not None else "",
        "longitude": str(branch.longitude) if branch.longitude is not None else "",
        "verified": branch.verified,
        "operational_status": branch.operational_status,
        "verification_flags": branch.verification_flags,
        "source_url": branch.source_url,
        "created_at": branch.created_at.isoformat(),
        "updated_at": branch.updated_at.isoformat(),
    }
    if include_internal:
        result.update(
            regional_manager=branch.regional_manager,
            branch_manager=branch.branch_manager,
            acting_manager=branch.acting_manager,
            region=branch.region,
            lending_enabled=branch.lending_enabled,
            branch_manager_disbursement_limit=str(branch.branch_manager_disbursement_limit) if branch.branch_manager_disbursement_limit is not None else "",
        )
        if workspace:
            manager = next(
                (
                    profile
                    for profile in workspace.data.get("profiles", [])
                    if profile.get("id") == branch.branch_manager
                ),
                None,
            )
            result["branch_manager_details"] = (
                {
                    "id": manager["id"],
                    "name": manager.get("name", ""),
                    "employee_id": manager.get("employeeId", ""),
                    "contact_number": manager.get("mobile", ""),
                    "email": manager.get("email", ""),
                }
                if manager
                else None
            )
    return result


def has_internal_branch_access(workspace, employee, branch):
    directory_id = employee.get("branchDirectoryId")
    if directory_id:
        return str(directory_id) == str(branch.pk)
    assigned_name = str(employee.get("branch", "")).strip()
    return (
        assigned_name == branch.branch_name
        and Branch.objects.filter(workspace=workspace, branch_name=assigned_name).count() == 1
    )


def visible_branches(workspace, employee, role, broad):
    branches = Branch.objects.filter(workspace=workspace)
    if broad:
        return branches
    domain.require(role == "Branch Manager", "Branch directory access is restricted.", 403)
    assigned_branch = str(employee.get("branch", "")).strip()
    domain.require(assigned_branch, "This account is not assigned to a branch.", 403)
    directory_id = employee.get("branchDirectoryId")
    if directory_id:
        return branches.filter(pk=directory_id)
    matches = branches.filter(branch_name=assigned_branch)
    return matches if matches.count() == 1 else branches.none()


def apply_filters(queryset, params):
    for parameter, field in (
        ("state_id", "state_geo_id"),
        ("district_id", "district_geo_id"),
        ("city_id", "city_geo_id"),
    ):
        value = params.get(parameter, "").strip()
        if value:
            domain.require(
                value.isdigit() and int(value) > 0,
                f"{parameter} must be a positive integer.",
            )
            queryset = queryset.filter(**{field: int(value)})
    for parameter, field in (
        ("state", "state"),
        ("district", "district"),
        ("city", "city"),
        ("outlet_type", "outlet_type"),
        ("operational_status", "operational_status"),
    ):
        value = params.get(parameter, "").strip()
        if value:
            queryset = queryset.filter(**{field + "__iexact": value})
    manager = params.get("branch_manager", "").strip()
    if manager:
        queryset = queryset.filter(branch_manager=manager)
    search = params.get("search", "").strip()
    if search:
        queryset = queryset.filter(
            Q(branch_name__icontains=search)
            | Q(branch_code__icontains=search)
            | Q(city__icontains=search)
            | Q(pincode__icontains=search)
        )
    verified = params.get("verified", "").strip().lower()
    if verified in ("true", "false"):
        queryset = queryset.filter(verified=verified == "true")
    return queryset


class BranchDirectory(APIView):
    def get(self, request):
        admin_endpoint = request.path.startswith("/api/v1/admin/branches/")
        workspace, employee, role, broad = identity(
            request, "branches.manage" if admin_endpoint else "dashboard.read"
        )
        if admin_endpoint:
            domain.require(broad, "Head Office administrator access is required.", 403)
        if broad:
            queryset = Branch.objects.filter(workspace=workspace)
        else:
            domain.require(role == "Branch Manager", "Branch directory access is restricted.", 403)
            queryset = Branch.objects.filter(workspace=workspace, verified=True)
        queryset = apply_filters(queryset, request.query_params)
        try:
            page = max(1, int(request.query_params.get("page", 1)))
            page_size = min(100, max(1, int(request.query_params.get("page_size", 25))))
        except ValueError:
            return Response({"detail": "Page and page_size must be integers."}, status=400)
        total = queryset.count()
        rows = queryset.select_related(
            "state_geo", "district_geo", "city_geo"
        )[(page - 1) * page_size : page * page_size]
        return Response(
            {
                "count": total,
                "page": page,
                "page_size": page_size,
                "pages": (total + page_size - 1) // page_size,
                "results": [
                    serialize(
                        branch,
                        include_internal=broad
                        or has_internal_branch_access(workspace, employee, branch),
                        workspace=workspace,
                    )
                    for branch in rows
                ],
            }
        )

    @transaction.atomic
    def post(self, request):
        workspace, employee, role, _ = identity(request, "branches.manage")
        branch = self.build_branch(request.data)
        branch.workspace = workspace
        branch.external_id = branch.external_id or "MANUAL-" + branch.dedupe_key[:32].upper()
        branch.source_url = ""
        branch.operational_status = "Under Verification"
        branch.verified = False
        domain.require(
            not Branch.objects.filter(workspace=workspace).filter(
                Q(external_id=branch.external_id) | Q(dedupe_key=branch.dedupe_key)
            ).exists(),
            "An outlet with this identifier or normalized name and address already exists.",
            409,
        )
        try:
            branch.full_clean()
        except ValidationError as error:
            return Response({"detail": error.message_dict}, status=400)
        branch.save()
        BranchDirectoryAudit.objects.create(
            branch=branch,
            actor=employee["id"],
            action="created",
            changes={"after": serialize(branch)},
        )
        return Response({"result": serialize(branch)}, status=201)

    @staticmethod
    def build_branch(data, branch=None):
        name = str(
            data.get(
                "branch_name",
                data.get("outlet_name", branch.branch_name if branch else ""),
            )
        ).strip()
        outlet_type = str(
            data.get("outlet_type", branch.outlet_type if branch else "")
        ).strip()
        domain.require(name, "Outlet name is required.")
        domain.require(outlet_type in OUTLET_TYPES, "Choose a valid outlet type.")
        address = str(data.get("address", branch.address if branch else "")).strip()
        geo = {
            field: str(data.get(field, getattr(branch, field, "")) or "").strip()
            for field in ("state", "city", "location")
        }
        address_identity = address or "|".join(
            " ".join(geo[field].split()).casefold()
            for field in ("location", "city", "state")
        )
        identity_text = "|".join(
            (" ".join(name.split()).casefold(), " ".join(address_identity.split()).casefold())
        )
        key = hashlib.sha256(identity_text.encode("utf-8")).hexdigest()
        result = branch or Branch()
        result.external_id = (
            str(data.get("external_id", "")).strip() or result.external_id
        )
        result.dedupe_key = key
        result.branch_name = name[:200]
        result.branch_code = str(
            data.get("branch_code", branch.branch_code if branch else "")
        ).strip()[:80]
        result.outlet_type = outlet_type
        for field, limit in (
            ("state", 80),
            ("district", 100),
            ("city", 100),
            ("location", 200),
            ("pincode", 12),
            ("contact_number", 40),
            ("email", 254),
            ("working_hours", 120),
            ("official_page_url", 500),
            ("google_maps_url", 500),
            ("regional_manager", 80),
            ("branch_manager", 80),
            ("acting_manager", 80),
            ("region", 100),
        ):
            if field in data:
                setattr(result, field, str(data[field] or "").strip()[:limit])
        result.address = address
        try:
            state_geo, district_geo, city_geo = resolve_geography_fields(
                data, branch
            )
        except ValidationError as error:
            errors = error.message_dict if hasattr(error, "message_dict") else {
                "location": error.messages
            }
            message = "; ".join(
                f"{field}: {', '.join(str(item) for item in messages)}"
                for field, messages in errors.items()
            )
            raise domain.DomainError(message) from error
        result.state_geo = state_geo
        result.district_geo = district_geo
        result.city_geo = city_geo
        if state_geo:
            result.state = state_geo.name
        elif "state" in data:
            result.state = str(data["state"] or "").strip()[:80]
        if district_geo:
            result.district = district_geo.name
        elif "district" in data or "state_id" in data:
            result.district = str(data.get("district", "") or "").strip()[:100]
        if city_geo:
            result.city = city_geo.name
        elif "city" in data or "district_id" in data or "state_id" in data:
            result.city = str(data.get("city", "") or "").strip()[:100]
        for field in ("latitude", "longitude"):
            if field in data:
                value = str(data[field] or "").strip()
                try:
                    number = Decimal(value) if value else None
                except InvalidOperation:
                    domain.require(False, f"{field} must be a number.")
                domain.require(
                    number is None
                    or number.is_finite()
                    and (-90 <= number <= 90 if field == "latitude" else -180 <= number <= 180),
                    f"{field} is outside its valid range.",
                )
                setattr(result, field, number)
        flags = [
            field
            for field in (
                "branch_code",
                "state",
                "district",
                "city",
                "location",
                "address",
                "pincode",
                "contact_number",
                "email",
                "working_hours",
                "official_page_url",
                "google_maps_url",
                "latitude",
                "longitude",
            )
            if getattr(result, field) in (None, "")
        ]
        if not result.external_id or result.external_id.startswith("MANUAL-"):
            flags.append("unique_outlet_id")
        result.verification_flags = flags
        return result


class BranchDirectoryDetail(APIView):
    def get(self, request, branch_id):
        workspace, employee, role, broad = identity(request)
        if broad:
            branch = Branch.objects.select_related(
                "state_geo", "district_geo", "city_geo"
            ).filter(workspace=workspace, pk=branch_id).first()
        else:
            domain.require(role == "Branch Manager", "Branch directory access is restricted.", 403)
            branch = Branch.objects.select_related(
                "state_geo", "district_geo", "city_geo"
            ).filter(workspace=workspace, pk=branch_id, verified=True).first()
        domain.require(branch, "Branch not found.", 404)
        include_internal = broad or has_internal_branch_access(
            workspace, employee, branch
        )
        return Response(
            {
                "result": serialize(
                    branch,
                    include_internal=include_internal,
                    workspace=workspace,
                )
            }
        )

    @transaction.atomic
    def put(self, request, branch_id):
        workspace, employee, role, _ = identity(request, "branches.manage")
        branch = Branch.objects.select_for_update().filter(
            workspace=workspace, pk=branch_id
        ).first()
        domain.require(branch, "Branch not found.", 404)
        before = serialize(branch)
        updated = BranchDirectory.build_branch(request.data, branch)
        duplicate = Branch.objects.filter(workspace=workspace).filter(
            Q(external_id=updated.external_id)
            | Q(dedupe_key=updated.dedupe_key)
        ).exclude(pk=branch.pk)
        domain.require(
            not duplicate.exists(),
            "An outlet with this identifier or normalized name and address already exists.",
            409,
        )
        status_value = request.data.get("operational_status")
        if status_value is not None:
            domain.require(status_value in OPERATIONAL_STATUSES, "Choose a valid operational status.")
            updated.operational_status = status_value
        if "verified" in request.data:
            verified_value = request.data["verified"]
            if isinstance(verified_value, str):
                verified_value = verified_value.lower() == "true"
            domain.require(isinstance(verified_value, bool), "verified must be true or false.")
            updated.verified = verified_value
            if updated.verified and updated.operational_status == "Under Verification":
                updated.operational_status = "Active"
            if not updated.verified:
                updated.operational_status = "Under Verification"
        if "lending_enabled" in request.data:
            lending_value = request.data["lending_enabled"]
            if isinstance(lending_value, str):
                lending_value = lending_value.lower() == "true"
            domain.require(isinstance(lending_value, bool), "lending_enabled must be true or false.")
            updated.lending_enabled = lending_value
        if "branch_manager_disbursement_limit" in request.data:
            raw_limit = request.data.get("branch_manager_disbursement_limit")
            if raw_limit in (None, ""):
                updated.branch_manager_disbursement_limit = None
            else:
                try:
                    limit = Decimal(str(raw_limit))
                except Exception:
                    domain.require(False, "Enter a valid Branch Manager disbursement limit.")
                domain.require(limit >= 0, "Disbursement limit cannot be negative.")
                updated.branch_manager_disbursement_limit = limit
        domain.require(
            updated.operational_status != "Active" or updated.verified,
            "An outlet must be verified before it can be marked active.",
            409,
        )
        domain.require(
            not updated.lending_enabled
            or updated.verified and updated.operational_status == "Active",
            "Lending can only be enabled for a verified, active outlet.",
            409,
        )
        try:
            updated.full_clean()
        except ValidationError as error:
            return Response({"detail": error.message_dict}, status=400)
        updated.save()
        BranchDirectoryAudit.objects.create(
            branch=updated,
            actor=employee["id"],
            action="updated",
            changes={"before": before, "after": serialize(updated)},
        )
        return Response({"result": serialize(updated)})


class BranchDirectoryFacets(APIView):
    def get(self, request, facet):
        workspace, employee, role, broad = identity(request)
        if broad:
            queryset = Branch.objects.filter(workspace=workspace)
        else:
            domain.require(role == "Branch Manager", "Branch directory access is restricted.", 403)
            queryset = Branch.objects.filter(workspace=workspace)
        if facet == "cities":
            state = request.query_params.get("state", "").strip()
            if state:
                queryset = queryset.filter(state__iexact=state)
            values = queryset.exclude(city="").values_list("city", flat=True).distinct()
        elif facet == "states":
            values = queryset.exclude(state="").values_list("state", flat=True).distinct()
        elif facet == "outlet-types":
            values = queryset.values_list("outlet_type", flat=True).distinct()
        else:
            return Response({"detail": "Unknown directory facet."}, status=404)
        return Response({"results": sorted(values, key=str.casefold)})


class BranchDirectoryStateWise(APIView):
    def get(self, request):
        workspace, employee, role, broad = identity(request)
        queryset = visible_branches(workspace, employee, role, broad)
        rows = queryset.values("state").annotate(
            total=Count("id"),
            verified=Count("id", filter=Q(verified=True)),
            active=Count("id", filter=Q(operational_status="Active")),
        ).order_by("state")
        return Response({"results": list(rows)})


class BranchDirectoryDashboard(APIView):
    def get(self, request):
        workspace, employee, role, broad = identity(request, "branches.manage")
        domain.require(broad, "Head Office administrator access is required.", 403)
        branches = apply_filters(
            Branch.objects.filter(workspace=workspace),
            request.query_params,
        ).select_related("state_geo", "district_geo", "city_geo")
        branch_rows = list(branches)
        branch_names = [branch.branch_name for branch in branch_rows]
        app_stats = {}
        for row in AutoLoanApplication.objects.filter(workspace=workspace).values(
            "branch", "status"
        ).annotate(total=Count("id"), requested=Sum("requested_amount")):
            stats = app_stats.setdefault(row["branch"], {"applications": 0, "statuses": {}, "requested": 0})
            stats["applications"] += row["total"]
            stats["statuses"][row["status"]] = row["total"]
            stats["requested"] += row["requested"] or 0

        def branch_location(branch, relation, legacy):
            related = getattr(branch, relation)
            return related.name if related else getattr(branch, legacy)

        outlet_state_counts = {}
        outlet_district_counts = {}
        outlet_city_counts = {}
        outlet_type_counts = {}
        state_applications = {}
        state_defaults = {
            "applications": 0,
            "pending_applications": 0,
            "approved_applications": 0,
            "rejected_applications": 0,
            "disbursed_applications": 0,
            "requested_amount": Decimal("0"),
            "disbursed_amount": Decimal("0"),
            "emi_collections": Decimal("0"),
            "outstanding_amount": Decimal("0"),
            "active_loan_accounts": 0,
            "overdue_loan_accounts": 0,
        }

        def state_metrics(state):
            return state_applications.setdefault(state, state_defaults.copy())

        branch_statistics = []
        for branch in branch_rows:
            state = branch_location(branch, "state_geo", "state")
            district = branch_location(branch, "district_geo", "district")
            city = branch_location(branch, "city_geo", "city")
            outlet_state_counts[state] = outlet_state_counts.get(state, 0) + 1
            outlet_district_counts[(state, district)] = (
                outlet_district_counts.get((state, district), 0) + 1
            )
            outlet_city_counts[(state, district, city)] = (
                outlet_city_counts.get((state, district, city), 0) + 1
            )
            outlet_type_counts[branch.outlet_type] = (
                outlet_type_counts.get(branch.outlet_type, 0) + 1
            )
            stats = app_stats.get(
                branch.branch_name,
                {"applications": 0, "statuses": {}, "requested": 0},
            )
            state_stats = state_metrics(state)
            state_stats["applications"] += stats["applications"]
            state_stats["pending_applications"] += sum(
                count
                for status, count in stats["statuses"].items()
                if status in ("submitted", "document_review", "credit_assessment", "awaiting_approval")
            )
            state_stats["approved_applications"] += sum(
                count
                for status, count in stats["statuses"].items()
                if status in ("approved", "sanctioned", "accepted", "disbursed", "closed")
            )
            state_stats["rejected_applications"] += stats["statuses"].get("rejected", 0)
            state_stats["disbursed_applications"] += stats["statuses"].get("disbursed", 0)
            state_stats["requested_amount"] += stats["requested"]
            branch_statistics.append(
                {
                    "branch_id": branch.pk,
                    "branch_name": branch.branch_name,
                    "branch_code": branch.branch_code,
                    "state": state,
                    "district": district,
                    "city": city,
                    "verified": branch.verified,
                    "operational_status": branch.operational_status,
                    "branch_manager": branch.branch_manager,
                    "applications": stats["applications"],
                    "requested_amount": str(stats["requested"]),
                }
            )

        outlet_state = [
            {"state": name, "total": total}
            for name, total in sorted(outlet_state_counts.items())
        ]
        outlet_district = [
            {"state": state, "district": district, "total": total}
            for (state, district), total in sorted(outlet_district_counts.items())
        ]
        outlet_city = [
            {"state": state, "district": district, "city": city, "total": total}
            for (state, district, city), total in sorted(outlet_city_counts.items())
        ]
        outlet_types = [
            {"outlet_type": name, "total": total}
            for name, total in sorted(outlet_type_counts.items())
        ]
        employees_by_branch = {}
        for profile in workspace.data.get("profiles", []):
            if (
                profile.get("role") != "Customer"
                and profile.get("active", True)
                and profile.get("branch") in branch_names
            ):
                name = profile.get("branch", "")
                employees_by_branch[name] = employees_by_branch.get(name, 0) + 1

        applications = AutoLoanApplication.objects.filter(
            workspace=workspace, branch__in=branch_names
        )
        accounts = AutoLoanAccount.objects.filter(
            workspace=workspace, application__branch__in=branch_names
        )
        disbursements = AutoDisbursement.objects.filter(
            workspace=workspace, application__branch__in=branch_names
        )
        payments = AutoPayment.objects.filter(
            workspace=workspace,
            account__application__branch__in=branch_names,
            status="settled",
        )
        state_by_branch = {
            branch.branch_name: branch_location(branch, "state_geo", "state")
            for branch in branch_rows
        }
        for row in disbursements.values("application__branch").annotate(
            total=Sum("amount")
        ):
            state = state_by_branch.get(row["application__branch"])
            if state is not None:
                state_metrics(state)["disbursed_amount"] += row["total"] or Decimal("0")
        for row in payments.values(
            "account__application__branch"
        ).annotate(total=Sum("amount")):
            state = state_by_branch.get(row["account__application__branch"])
            if state is not None:
                state_metrics(state)["emi_collections"] += row["total"] or Decimal("0")
        for row in accounts.values(
            "application__branch", "status"
        ).annotate(total=Count("id"), outstanding=Sum("outstanding_principal")):
            state = state_by_branch.get(row["application__branch"])
            if state is not None:
                stats = state_metrics(state)
                stats["outstanding_amount"] += row["outstanding"] or Decimal("0")
                if row["status"] in ("active", "overdue"):
                    stats["active_loan_accounts"] += row["total"]
                if row["status"] == "overdue":
                    stats["overdue_loan_accounts"] += row["total"]
        state_statistics = {
            state: {
                key: str(value) if isinstance(value, Decimal) else value
                for key, value in stats.items()
            }
            for state, stats in state_applications.items()
        }
        return Response(
            {
                "total_outlets": branches.count(),
                "verified_locations": branches.filter(verified=True).count(),
                "active_branches": branches.filter(operational_status="Active").count(),
                "manager_allocation": {
                    "assigned": branches.exclude(branch_manager="").count(),
                    "unassigned": branches.filter(branch_manager="").count(),
                },
                "outlet_types": outlet_types,
                "state_distribution": outlet_state,
                "district_distribution": outlet_district,
                "city_distribution": outlet_city,
                "employee_distribution": employees_by_branch,
                "state_application_statistics": state_statistics,
                "loan_statistics": {
                    "applications": applications.count(),
                    "pending_applications": applications.filter(
                        status__in=("submitted", "document_review", "credit_assessment", "awaiting_approval")
                    ).count(),
                    "approved_applications": applications.filter(
                        status__in=("approved", "sanctioned", "accepted", "disbursed", "closed")
                    ).count(),
                    "rejected_applications": applications.filter(status="rejected").count(),
                    "disbursed_applications": applications.filter(status="disbursed").count(),
                    "requested_amount": str(
                        applications.aggregate(total=Sum("requested_amount"))["total"] or 0
                    ),
                    "disbursed_amount": str(
                        disbursements.aggregate(total=Sum("amount"))["total"] or 0
                    ),
                    "active_loan_accounts": accounts.filter(status="active").count(),
                    "overdue_loan_accounts": accounts.filter(status="overdue").count(),
                    "outstanding_amount": str(
                        accounts.exclude(status="closed").aggregate(
                            total=Sum("outstanding_principal")
                        )["total"]
                        or 0
                    ),
                    "emi_collections": str(
                        payments.aggregate(total=Sum("amount"))["total"] or 0
                    ),
                },
                "branches": branch_statistics,
            }
        )


class BranchDirectoryAssignment(APIView):
    @transaction.atomic
    def post(self, request, branch_id):
        workspace, employee, role, _ = identity(request, "branches.manage")
        workspace = Workspace.objects.select_for_update().get(pk=workspace.pk)
        employee = next(
            profile
            for profile in workspace.data.get("profiles", [])
            if profile.get("id") == request.lending_identity[1]
        )
        branch = Branch.objects.select_for_update().filter(
            workspace=workspace, pk=branch_id
        ).first()
        domain.require(branch, "Branch not found.", 404)
        domain.require(
            branch.verified and branch.operational_status == "Active",
            "Only verified, active outlets can receive a manager.",
            409,
        )
        manager_id = str(request.data.get("branch_manager", "")).strip()
        acting_id = str(request.data.get("acting_manager", "")).strip()
        domain.require(
            not manager_id or manager_id != acting_id,
            "The primary and acting manager must be different employees.",
        )
        profiles = {
            profile["id"]: profile for profile in workspace.data.get("profiles", [])
        }
        manager = profiles.get(manager_id) if manager_id else None
        acting = profiles.get(acting_id) if acting_id else None
        domain.require(
            not manager_id
            or manager
            and manager.get("role") == "Branch Manager"
            and manager.get("active", True),
            "Select an existing Branch Manager profile.",
        )
        if acting_id:
            domain.require(
                acting
                and acting.get("role") == "Branch Manager"
                and acting.get("active", True),
                "Select an existing active Branch Manager profile.",
            )
            domain.require(manager, "Assign a primary manager before an acting manager.")
        for selected in (manager, acting):
            if selected:
                occupied = Branch.objects.filter(
                    workspace=workspace,
                ).filter(
                    Q(branch_manager=selected["id"])
                    | Q(acting_manager=selected["id"])
                ).exclude(pk=branch.pk).exists()
                domain.require(not occupied, "A Branch Manager can have only one primary branch assignment.", 409)
        before = serialize(branch)
        former_ids = {branch.branch_manager, branch.acting_manager} - {manager_id, acting_id, ""}
        for former_id in former_ids:
            former = profiles.get(former_id)
            if former and str(former.get("branchDirectoryId", "")) == str(branch.pk):
                former.pop("branchDirectoryId", None)
                former["branch"] = ""
                former["branchDirectoryUnassigned"] = True
        branch.branch_manager = manager_id
        branch.acting_manager = acting_id
        if manager:
            manager["branch"] = branch.branch_name
            manager["branchDirectoryId"] = branch.pk
            manager.pop("branchDirectoryUnassigned", None)
        if acting:
            acting["branch"] = branch.branch_name
            acting["branchDirectoryId"] = branch.pk
            acting.pop("branchDirectoryUnassigned", None)
        workspace.save(update_fields=["data"])
        branch.save(update_fields=["branch_manager", "acting_manager", "updated_at"])
        BranchDirectoryAudit.objects.create(
            branch=branch,
            actor=employee["id"],
            action="manager_assigned",
            changes={"before": before, "after": serialize(branch)},
        )
        return Response({"result": serialize(branch)})


class BranchDirectoryManagers(APIView):
    def get(self, request):
        workspace, employee, role, broad = identity(request, "branches.manage")
        domain.require(broad, "Head Office administrator access is required.", 403)
        managers = [
            profile
            for profile in workspace.data.get("profiles", [])
            if profile.get("role") == "Branch Manager"
            and profile.get("active", True)
        ]
        return Response(
            {
                "count": len(managers),
                "results": [
                    {
                        "id": profile["id"],
                        "name": profile.get("name", ""),
                        "employee_id": profile.get("employeeId", ""),
                        "email": profile.get("email", ""),
                        "contact_number": profile.get("mobile", ""),
                        "branch_directory_id": profile.get("branchDirectoryId", ""),
                    }
                    for profile in managers
                ],
            }
        )


class BranchDirectoryPerformance(APIView):
    def get(self, request, branch_id):
        workspace, employee, role, broad = identity(request)
        branch = visible_branches(workspace, employee, role, broad).filter(pk=branch_id).first()
        domain.require(branch, "Branch not found.", 404)
        domain.require(
            branch.verified and branch.operational_status == "Active" and branch.lending_enabled,
            "Loan operations are not enabled for this branch.",
            403,
        )
        applications = AutoLoanApplication.objects.filter(
            workspace=workspace, branch=branch.branch_name
        )
        accounts = AutoLoanAccount.objects.filter(
            workspace=workspace, application__branch=branch.branch_name
        )
        payment_total = AutoPayment.objects.filter(
            workspace=workspace,
            account__application__branch=branch.branch_name,
            status="settled",
        ).aggregate(total=Sum("amount"))["total"] or 0
        return Response(
            {
                "branch_id": branch.pk,
                "total_applications": applications.count(),
                "pending_applications": applications.filter(
                    status__in=("submitted", "document_review", "credit_assessment", "awaiting_approval")
                ).count(),
                "approved_applications": applications.filter(status__in=("approved", "sanctioned", "accepted", "disbursed", "closed")).count(),
                "rejected_applications": applications.filter(status="rejected").count(),
                "disbursed_loans": applications.filter(status="disbursed").count(),
                "total_loan_amount": str(applications.aggregate(total=Sum("requested_amount"))["total"] or 0),
                "active_loan_accounts": accounts.filter(status__in=("active", "overdue")).count(),
                "total_emi_collections": str(payment_total),
                "overdue_loan_accounts": accounts.filter(status="overdue").count(),
                "outstanding_amount": str(accounts.aggregate(total=Sum("outstanding_principal"))["total"] or 0),
            }
        )


class BranchDirectoryEmployees(APIView):
    def get(self, request, branch_id):
        workspace, employee, role, broad = identity(request)
        branch = visible_branches(workspace, employee, role, broad).filter(pk=branch_id).first()
        domain.require(branch, "Branch not found.", 404)
        employees = [
            profile
            for profile in workspace.data.get("profiles", [])
            if profile.get("role") != "Customer"
            and (
                profile.get("branchDirectoryId") == branch.pk
                or (
                    not profile.get("branchDirectoryId")
                    and profile.get("branch") == branch.branch_name
                )
            )
        ]
        return Response(
            {
                "count": len(employees),
                "results": [
                    {
                        "id": profile["id"],
                        "employee_id": profile.get("employeeId", ""),
                        "name": profile.get("name", ""),
                        "role": profile.get("role", ""),
                        "email": profile.get("email", ""),
                        "mobile": profile.get("mobile", ""),
                        "active": profile.get("active", True),
                    }
                    for profile in employees
                ],
            }
        )


class BranchDirectoryImport(APIView):
    parser_classes = [MultiPartParser, FormParser]

    @transaction.atomic
    def post(self, request):
        workspace, employee, _, _ = identity(request, "branches.manage")
        upload = request.FILES.get("file")
        domain.require(upload, "Upload an official outlet CSV file.")
        domain.require(
            upload.size <= 10 * 1024 * 1024,
            "The outlet CSV must be 10 MB or smaller.",
            413,
        )
        payload = upload.read()
        try:
            reader = csv.DictReader(io.StringIO(payload.decode("utf-8-sig")))
            rows = list(reader)
        except UnicodeDecodeError:
            return Response({"detail": "CSV must be encoded as UTF-8."}, status=400)
        domain.require(rows, "CSV contains no outlet records.")

        from django.core.management import CommandError
        from lending.management.commands.import_varun_outlets import Command

        command = Command()
        try:
            prepared = [command.prepare(row, index) for index, row in enumerate(rows, 2)]
        except CommandError as error:
            return Response({"detail": str(error)}, status=400)
        domain.require(
            len({item["external_id"] for item in prepared}) == len(prepared),
            "CSV contains duplicate outlet identifiers.",
        )
        domain.require(
            len({item["dedupe_key"] for item in prepared}) == len(prepared),
            "CSV contains duplicate normalized outlet names and addresses.",
        )

        changes = []
        counts = {"new": 0, "updated": 0, "unchanged": 0}
        for item in prepared:
            records = Branch.objects.filter(workspace=workspace)
            by_external = records.filter(external_id=item["external_id"]).first()
            by_key = records.filter(dedupe_key=item["dedupe_key"]).first()
            domain.require(
                not (by_external and by_key and by_external.pk != by_key.pk),
                "An outlet identifier and normalized name/address match different records.",
                409,
            )
            existing = by_external or by_key
            state = command.classify(existing, item)
            counts[state] += 1
            changes.append((state, existing, item))

        apply_changes = str(request.data.get("apply", "")).lower() == "true"
        batch = BranchDirectoryImportBatch.objects.create(
            workspace=workspace,
            uploaded_by=employee["id"],
            file_name=upload.name[:255],
            file_sha256=sha256(payload).hexdigest(),
            applied=apply_changes,
            total_records=len(prepared),
            created_records=counts["new"],
            updated_records=counts["updated"],
            unchanged_records=counts["unchanged"],
        )
        if apply_changes:
            for state, existing, item in changes:
                if state == "unchanged":
                    continue
                if existing is None:
                    branch = Branch.objects.create(workspace=workspace, **item)
                    action = "import_created"
                else:
                    for key, value in item.items():
                        if key in ("verified", "operational_status"):
                            continue
                        setattr(existing, key, value)
                    existing.verified = False
                    existing.operational_status = "Under Verification"
                    existing.save()
                    branch = existing
                    action = "import_updated"
                BranchDirectoryAudit.objects.create(
                    branch=branch,
                    actor=employee["id"],
                    action=action,
                    changes={"batch_id": batch.pk},
                )
        return Response(
            {
                "batch_id": batch.pk,
                "applied": apply_changes,
                "counts": counts,
                "records": [
                    {
                        "action": state,
                        "external_id": item["external_id"],
                        "branch_name": item["branch_name"],
                        "outlet_type": item["outlet_type"],
                        "state": item["state"],
                        "city": item["city"],
                        "verification_flags": item["verification_flags"],
                    }
                    for state, _, item in changes
                ],
                "message": "Import preview recorded." if not apply_changes else "Import applied; changed outlets require verification.",
            },
            status=201,
        )


class BranchDirectoryImportHistory(APIView):
    def get(self, request):
        workspace, _, _, _ = identity(request, "branches.manage")
        history = BranchDirectoryImportBatch.objects.filter(workspace=workspace)[:100]
        return Response(
            {
                "results": [
                    {
                        "id": item.pk,
                        "uploaded_by": item.uploaded_by,
                        "file_name": item.file_name,
                        "applied": item.applied,
                        "total_records": item.total_records,
                        "created_records": item.created_records,
                        "updated_records": item.updated_records,
                        "unchanged_records": item.unchanged_records,
                        "created_at": item.created_at.isoformat(),
                    }
                    for item in history
                ]
            }
        )

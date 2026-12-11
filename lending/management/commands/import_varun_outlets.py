import csv
import hashlib
import re
import unicodedata
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import URLValidator, validate_email
from django.db import transaction

from lending.geography import match_geography
from lending.models import Branch, BranchDirectoryAudit, BranchDirectoryImport, Workspace


SOURCE_URL = "https://www.varunmaruti.com/products/outlets"
OUTLET_TYPES = {
    "showroom": "Showroom",
    "workshop": "Workshop",
    "true value": "True Value",
    "driving school": "Driving School",
    "driving schools": "Driving School",
}
FIELDS = (
    "branch_code",
    "branch_name",
    "outlet_type",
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
)


def normalized(value):
    value = unicodedata.normalize("NFKC", value or "")
    return re.sub(r"\s+", " ", value).strip().casefold()


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def cell(row, *names):
    for name in names:
        value = row.get(name, "")
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


def decimal_cell(value, field_name):
    if not value:
        return None
    try:
        result = Decimal(value)
    except InvalidOperation as error:
        raise CommandError(f"Invalid {field_name} value: {value}") from error
    if not result.is_finite():
        raise CommandError(f"Invalid {field_name} value: {value}")
    lower, upper = (-90, 90) if field_name == "latitude" else (-180, 180)
    if not lower <= result <= upper:
        raise CommandError(f"{field_name.capitalize()} is outside its valid range.")
    return result


class Command(BaseCommand):
    help = "Preview or import an administrator-reviewed Varun Motors outlet CSV."

    def add_arguments(self, parser):
        parser.add_argument("--file", required=True, help="UTF-8 CSV from the official outlet directory.")
        parser.add_argument("--workspace", required=True, help="Workspace UUID to import into.")
        parser.add_argument("--apply", action="store_true", help="Apply the previewed changes.")
        parser.add_argument(
            "--approved-by",
            help="Administrator actor ID/name approving this import; required with --apply.",
        )

    def handle(self, *args, **options):
        file_path = Path(options["file"])
        if not file_path.is_file():
            raise CommandError(f"CSV file not found: {file_path}")
        if options["apply"] and not options["approved_by"]:
            raise CommandError("--approved-by is required when using --apply.")
        try:
            workspace = Workspace.objects.get(pk=options["workspace"])
        except (Workspace.DoesNotExist, ValueError) as error:
            raise CommandError("Workspace was not found.") from error

        payload = file_path.read_bytes()
        try:
            rows = list(csv.DictReader(payload.decode("utf-8-sig").splitlines()))
        except UnicodeDecodeError as error:
            raise CommandError("CSV must be encoded as UTF-8.") from error
        if not rows:
            raise CommandError("CSV contains no outlet records.")

        prepared = [self.prepare(row, index) for index, row in enumerate(rows, 2)]
        if len({item["external_id"] for item in prepared}) != len(prepared):
            raise CommandError("CSV contains duplicate outlet identifiers.")
        if len({item["dedupe_key"] for item in prepared}) != len(prepared):
            raise CommandError("CSV contains duplicate normalized outlet names and addresses.")

        changes = []
        counts = {"new": 0, "updated": 0, "unchanged": 0}
        for item in prepared:
            branches = Branch.objects.filter(workspace=workspace)
            by_external = branches.filter(external_id=item["external_id"]).first()
            by_key = branches.filter(dedupe_key=item["dedupe_key"]).first()
            if by_external and by_key and by_external.pk != by_key.pk:
                raise CommandError(
                    "An outlet identifier and normalized name/address match different records."
                )
            existing = by_external or by_key
            status = self.classify(existing, item)
            counts[status] += 1
            changes.append((status, existing, item))

        approved_by = options["approved_by"] or "preview"
        with transaction.atomic():
            batch = BranchDirectoryImport.objects.create(
                workspace=workspace,
                uploaded_by=approved_by,
                file_name=file_path.name,
                file_sha256=hashlib.sha256(payload).hexdigest(),
                applied=options["apply"],
                total_records=len(prepared),
                created_records=counts["new"],
                updated_records=counts["updated"],
                unchanged_records=counts["unchanged"],
            )
            if options["apply"]:
                for status, existing, item in changes:
                    if status == "unchanged":
                        continue
                    if existing is None:
                        branch = Branch.objects.create(workspace=workspace, **item)
                        action = "import_created"
                        before = {}
                    else:
                        before = self.snapshot(existing)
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
                        actor=approved_by,
                        action=action,
                        changes={"before": before, "after": self.snapshot(branch), "batch_id": batch.pk},
                    )

        self.stdout.write(
            self.style.SUCCESS(
                f"{'Applied' if options['apply'] else 'Preview'}: "
                f"{counts['new']} new, {counts['updated']} updated, "
                f"{counts['unchanged']} unchanged. Batch {batch.pk}."
            )
        )

    def prepare(self, row, line_number):
        row = {normalized(key).replace(" ", "_"): value for key, value in row.items() if key}
        name = cell(row, "branch_name", "outlet_name", "name")
        outlet_type = cell(row, "outlet_type", "service_type", "type")
        outlet_type = OUTLET_TYPES.get(normalized(outlet_type))
        if not name:
            raise CommandError(f"Line {line_number}: outlet name is required.")
        if not outlet_type:
            raise CommandError(f"Line {line_number}: unsupported or missing outlet type.")

        item = {
            "branch_name": name[:200],
            "branch_code": cell(row, "branch_code", "outlet_code", "code")[:80],
            "outlet_type": outlet_type,
            "state": cell(row, "state")[:80],
            "district": cell(row, "district")[:100],
            "city": cell(row, "city")[:100],
            "location": cell(row, "location", "locality")[:200],
            "address": cell(row, "address", "complete_address"),
            "pincode": cell(row, "pincode", "pin_code", "postal_code")[:12],
            "contact_number": cell(row, "contact_number", "phone", "mobile")[:40],
            "email": cell(row, "email", "email_address")[:254],
            "working_hours": cell(row, "working_hours", "hours")[:120],
            "official_page_url": cell(row, "official_page_url", "outlet_page_url")[:500],
            "google_maps_url": cell(row, "google_maps_url", "maps_url")[:500],
            "latitude": decimal_cell(cell(row, "latitude"), "latitude"),
            "longitude": decimal_cell(cell(row, "longitude"), "longitude"),
            "source_url": SOURCE_URL,
            "verified": False,
            "operational_status": "Under Verification",
        }
        state_geo, district_geo, city_geo = match_geography(
            item["state"], item["district"], item["city"]
        )
        item.update(
            state_geo=state_geo,
            district_geo=district_geo,
            city_geo=city_geo,
        )
        for key in ("email",):
            if item[key]:
                try:
                    validate_email(item[key])
                except ValidationError as error:
                    raise CommandError(f"Line {line_number}: invalid email address.") from error
        for key in ("official_page_url", "google_maps_url"):
            if item[key]:
                try:
                    URLValidator()(item[key])
                except ValidationError as error:
                    raise CommandError(f"Line {line_number}: invalid {key}.") from error

        identity = cell(row, "unique_outlet_id", "external_id", "outlet_id")
        address_identity = item["address"] or "|".join(
            normalized(item[key]) for key in ("location", "city", "state")
        )
        dedupe_source = "|".join(
            (normalized(item["branch_name"]), normalized(address_identity))
        )
        item["dedupe_key"] = digest(dedupe_source)
        item["external_id"] = identity or "VARUN-" + item["dedupe_key"][:32].upper()
        item["verification_flags"] = [
            key
            for key in (
                "branch_code",
                "unique_outlet_id",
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
            if item.get(key) in (None, "") and (key != "unique_outlet_id" or not identity)
        ]
        return item

    @staticmethod
    def classify(existing, item):
        if existing is None:
            return "new"
        source_fields = (
            "branch_name",
            "branch_code",
            "outlet_type",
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
            "source_url",
            "verification_flags",
            "external_id",
            "dedupe_key",
        )
        if any(getattr(existing, key) != item[key] for key in source_fields) or any(
            getattr(existing, f"{key}_id")
            != (item[key].pk if item[key] else None)
            for key in ("state_geo", "district_geo", "city_geo")
        ):
            return "updated"
        return "unchanged"

    @staticmethod
    def snapshot(branch):
        return {
            key: str(getattr(branch, key) or "")
            for key in FIELDS
            + (
                "external_id",
                "operational_status",
                "lending_enabled",
                "state_geo_id",
                "district_geo_id",
                "city_geo_id",
            )
        }

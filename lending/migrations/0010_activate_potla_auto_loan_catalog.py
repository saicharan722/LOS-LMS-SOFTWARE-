from django.db import migrations


PRODUCTS = [
    ("new_car","New Car Loan",100000,10000000,8.75,12,84,90),
    ("used_car","Used Car Loan",75000,7500000,10.25,12,72,85),
    ("two_wheeler","Two-Wheeler Loan",25000,500000,11.5,6,60,90),
    ("commercial_vehicle","Commercial Vehicle Loan",300000,50000000,11,12,84,85),
    ("electric_vehicle","Electric Vehicle Loan",50000,5000000,8.5,12,84,90),
    ("taxi_cab","Taxi and Cab Loan",200000,2500000,10.75,12,72,85),
    ("loan_against_car","Loan Against Car",50000,5000000,12,12,60,70),
    ("used_vehicle_refinance","Used Vehicle Refinance",75000,7500000,10.75,12,72,85),
    ("balance_transfer","Automobile Loan Balance Transfer",100000,15000000,9.75,12,84,85),
]


def forwards(apps, schema_editor):
    Workspace = apps.get_model("lending", "Workspace")
    AutoLoanProduct = apps.get_model("lending", "AutoLoanProduct")
    for workspace in Workspace.objects.all().iterator():
        data = workspace.data if isinstance(workspace.data, dict) else {}
        legacy = [
            p for p in data.get("products", [])
            if p.get("category") in ("Home Loan", "Credit Card Loan")
        ]
        archived = data.get("archivedLegacyProducts", [])
        archived_by_id = {p.get("id"): p for p in archived}
        for product in legacy:
            archived_by_id[product.get("id")] = product
        data["archivedLegacyProducts"] = list(archived_by_id.values())
        data["products"] = [
            {"id": "PA-200", "name": "New Car Loan", "description": "Finance a new passenger car.", "category": "POTLA Auto Loan", "productType": "new_car", "rate": 8.75, "fee": 1, "min": 100000, "max": 10000000, "minTerm": 12, "maxTerm": 84, "active": True, "version": 1},
            {"id": "PA-201", "name": "Used Car Loan", "description": "Finance a pre-owned car.", "category": "POTLA Auto Loan", "productType": "used_car", "rate": 10.25, "fee": 1.5, "min": 75000, "max": 7500000, "minTerm": 12, "maxTerm": 72, "active": True, "version": 1},
            {"id": "PA-202", "name": "Two-Wheeler Loan", "description": "Finance motorcycles and scooters.", "category": "POTLA Auto Loan", "productType": "two_wheeler", "rate": 11.5, "fee": 1.5, "min": 25000, "max": 500000, "minTerm": 6, "maxTerm": 60, "active": True, "version": 1},
            {"id": "PA-203", "name": "Commercial Vehicle Loan", "description": "Finance buses, trucks and commercial vehicles.", "category": "POTLA Auto Loan", "productType": "commercial_vehicle", "rate": 11, "fee": 1.5, "min": 300000, "max": 50000000, "minTerm": 12, "maxTerm": 84, "active": True, "version": 1},
            {"id": "PA-204", "name": "Electric Vehicle Loan", "description": "Finance new and used electric vehicles.", "category": "POTLA Auto Loan", "productType": "electric_vehicle", "rate": 8.5, "fee": 1, "min": 50000, "max": 5000000, "minTerm": 12, "maxTerm": 84, "active": True, "version": 1},
            {"id": "PA-205", "name": "Taxi and Cab Loan", "description": "Finance taxi and cab operations.", "category": "POTLA Auto Loan", "productType": "taxi_cab", "rate": 10.75, "fee": 1.5, "min": 200000, "max": 2500000, "minTerm": 12, "maxTerm": 72, "active": True, "version": 1},
            {"id": "PA-209", "name": "Loan Against Car", "description": "Release funds against an owned vehicle.", "category": "POTLA Auto Loan", "productType": "loan_against_car", "rate": 12, "fee": 1.5, "min": 50000, "max": 5000000, "minTerm": 12, "maxTerm": 60, "active": True, "version": 1},
            {"id": "PA-210", "name": "Used Vehicle Refinance", "description": "Refinance an existing used vehicle loan.", "category": "POTLA Auto Loan", "productType": "used_vehicle_refinance", "rate": 10.75, "fee": 1.25, "min": 75000, "max": 7500000, "minTerm": 12, "maxTerm": 72, "active": True, "version": 1},
            {"id": "PA-211", "name": "Automobile Loan Balance Transfer", "description": "Transfer an existing automobile loan to POTLA.", "category": "POTLA Auto Loan", "productType": "balance_transfer", "rate": 9.75, "fee": 1, "min": 100000, "max": 15000000, "minTerm": 12, "maxTerm": 84, "active": True, "version": 1},
        ]
        legacy_applications = [
            application for application in data.get("applications", [])
            if application.get("category") in ("Home Loan", "Credit Card Loan")
        ]
        if legacy_applications:
            archived_applications = data.setdefault("archivedLegacyApplications", [])
            archived_ids = {application.get("id") for application in archived_applications}
            for application in legacy_applications:
                if application.get("id") not in archived_ids:
                    archived_applications.append(application)
            data["applications"] = [
                application for application in data.get("applications", [])
                if application.get("category") not in ("Home Loan", "Credit Card Loan")
            ]
        for code, name, minimum, maximum, rate, min_term, max_term, ltv in PRODUCTS:
            AutoLoanProduct.objects.update_or_create(
                workspace=workspace,
                code=code,
                defaults={
                    "name": name,
                    "product_type": code,
                    "description": "POTLA " + name,
                    "minimum_amount": minimum,
                    "maximum_amount": maximum,
                    "interest_rate": rate,
                    "minimum_tenure_months": min_term,
                    "maximum_tenure_months": max_term,
                    "maximum_ltv_percent": ltv,
                    "down_payment_percent": 100 - ltv,
                    "minimum_credit_score": 650,
                    "active": True,
                },
            )
        workspace.data = data
        workspace.save(update_fields=["data"])


class Migration(migrations.Migration):
    dependencies = [("lending", "0009_archive_legacy_product_catalog")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]

from django.db import migrations


def archive_legacy_catalog(apps, schema_editor):
    Workspace = apps.get_model("lending", "Workspace")
    for workspace in Workspace.objects.all().iterator():
        data = workspace.data if isinstance(workspace.data, dict) else {}
        products = data.get("products", [])
        legacy = [
            product for product in products
            if product.get("category") in ("Home Loan", "Credit Card Loan")
        ]
        if legacy:
            archived = data.setdefault("archivedLegacyProducts", [])
            archived_ids = {product.get("id") for product in archived}
            for product in legacy:
                if product.get("id") not in archived_ids:
                    archived.append(product)
            data["products"] = [
                product for product in products
                if product.get("category") not in ("Home Loan", "Credit Card Loan")
            ]
            workspace.data = data
            workspace.save(update_fields=["data"])


class Migration(migrations.Migration):
    dependencies = [
        ("lending", "0008_autoeligibilityresult_eligible"),
    ]

    operations = [
        migrations.RunPython(archive_legacy_catalog, migrations.RunPython.noop),
    ]
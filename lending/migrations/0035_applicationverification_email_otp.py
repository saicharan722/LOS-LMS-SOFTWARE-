from django.db import migrations, models


def move_pending_verifications_to_email(apps, schema_editor):
    Verification = apps.get_model("lending", "LoanApplicationVerification")
    Workspace = apps.get_model("lending", "Workspace")
    database = schema_editor.connection.alias

    for record in Verification.objects.using(database).filter(
        status__in=("pending", "delivery_failed")
    ).iterator():
        workspace = Workspace.objects.using(database).get(pk=record.workspace_id)
        profile = next(
            (
                person
                for person in workspace.data.get("profiles", [])
                if person.get("id") == record.actor
            ),
            {},
        )
        address = str(profile.get("email", "")).strip().lower()
        record.email = address
        record.status = "delivery_failed" if address else "failed"
        if address and not record.application_reference:
            record.application_reference = f"LN-{record.pk.hex[:8].upper()}"
        record.otp_hash = ""
        record.last_sent_at = None
        record.save(
            using=database,
            update_fields=(
                "email",
                "status",
                "application_reference",
                "otp_hash",
                "last_sent_at",
            ),
        )


class Migration(migrations.Migration):
    dependencies = [
        ("lending", "0034_loanapplicationverification"),
    ]

    operations = [
        migrations.AddField(
            model_name="loanapplicationverification",
            name="email",
            field=models.EmailField(blank=True, default="", max_length=254),
        ),
        migrations.AlterField(
            model_name="loanapplicationverification",
            name="status",
            field=models.CharField(
                choices=[
                    ("pending", "Pending email verification"),
                    ("delivery_failed", "OTP delivery failed"),
                    ("expired", "Verification expired"),
                    ("failed", "Verification failed"),
                    ("submitted", "Submitted"),
                ],
                default="pending",
                max_length=20,
            ),
        ),
        migrations.RunPython(
            move_pending_verifications_to_email,
            migrations.RunPython.noop,
        ),
    ]

from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("lending", "0036_verification_confirmation_email"),
    ]

    operations = [
        migrations.CreateModel(
            name="LoanContactVerification",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "actor",
                    models.CharField(max_length=80),
                ),
                (
                    "channel",
                    models.CharField(
                        choices=[("sms", "SMS"), ("email", "Email")],
                        max_length=8,
                    ),
                ),
                (
                    "identifier",
                    models.CharField(max_length=254),
                ),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("pending", "Pending"),
                            ("verified", "Verified"),
                            ("expired", "Expired"),
                            ("failed", "Failed"),
                        ],
                        default="pending",
                        max_length=12,
                    ),
                ),
                (
                    "last_sent_at",
                    models.DateTimeField(blank=True, null=True),
                ),
                (
                    "verified_at",
                    models.DateTimeField(blank=True, null=True),
                ),
                (
                    "created_at",
                    models.DateTimeField(auto_now_add=True),
                ),
                (
                    "updated_at",
                    models.DateTimeField(auto_now=True),
                ),
                (
                    "workspace",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        to="lending.workspace",
                    ),
                ),
            ],
        ),
        migrations.AddConstraint(
            model_name="loancontactverification",
            constraint=models.UniqueConstraint(
                fields=("workspace", "actor", "channel"),
                name="lcverify_owner_channel",
            ),
        ),
        migrations.AddIndex(
            model_name="loancontactverification",
            index=models.Index(
                fields=["workspace", "actor", "channel", "status"],
                name="lcverify_status_idx",
            ),
        ),
    ]

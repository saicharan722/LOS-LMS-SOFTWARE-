# Generated for the Varun Motors disbursement workflow.
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("lending", "0021_branch_branch_manager_disbursement_limit_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="loandisbursement",
            name="disbursement_type",
            field=models.CharField(default="dealer", max_length=16),
        ),
        migrations.AddField(
            model_name="loandisbursement",
            name="beneficiary_reference",
            field=models.CharField(blank=True, max_length=80),
        ),
        migrations.AddField(
            model_name="loandisbursement",
            name="provider_name",
            field=models.CharField(blank=True, max_length=80),
        ),
        migrations.CreateModel(
            name="DisbursementChecklist",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("stage", models.CharField(max_length=16)),
                ("values", models.JSONField(default=dict)),
                ("completed", models.BooleanField(default=False)),
                ("completed_by", models.CharField(max_length=80)),
                ("completed_at", models.DateTimeField(blank=True, null=True)),
                ("case", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="checklists", to="lending.loandisbursement")),
            ],
        ),
        migrations.CreateModel(
            name="DisbursementApproval",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("actor", models.CharField(max_length=80)),
                ("role", models.CharField(max_length=80)),
                ("decision", models.CharField(max_length=16)),
                ("amount", models.DecimalField(decimal_places=2, max_digits=14)),
                ("reference", models.CharField(max_length=40)),
                ("remarks", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("case", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="approvals", to="lending.loandisbursement")),
            ],
            options={"ordering": ["created_at", "pk"]},
        ),
    ]

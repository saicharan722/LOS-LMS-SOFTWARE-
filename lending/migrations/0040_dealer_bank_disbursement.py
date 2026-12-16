import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("lending", "0039_customerkyc_kycconsent_kycverification_and_more"),
    ]

    operations = [
        migrations.CreateModel(
            name="DealerBankAccount",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("account_holder_name", models.CharField(max_length=160)),
                ("bank_name", models.CharField(max_length=120)),
                ("branch_name", models.CharField(max_length=120)),
                ("bank_branch_address", models.CharField(blank=True, max_length=500)),
                ("account_number_encrypted", models.TextField()),
                ("account_number_last_four", models.CharField(max_length=4)),
                ("account_fingerprint", models.CharField(db_index=True, max_length=64)),
                ("ifsc_code", models.CharField(max_length=11)),
                ("account_type", models.CharField(choices=[("current", "Current"), ("savings", "Savings")], max_length=8)),
                ("bank_proof", models.FileField(blank=True, upload_to="dealer-bank-proofs/")),
                ("verification_status", models.CharField(choices=[("pending", "Pending verification"), ("verified", "Verified"), ("rejected", "Rejected")], default="pending", max_length=16)),
                ("is_active", models.BooleanField(default=True)),
                ("created_by", models.CharField(max_length=80)),
                ("updated_by", models.CharField(blank=True, max_length=80)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("dealer", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="bank_accounts", to="lending.autodealer")),
                ("workspace", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="lending.workspace")),
            ],
            options={"ordering": ["-updated_at"]},
        ),
        migrations.AddIndex(
            model_name="dealerbankaccount",
            index=models.Index(fields=["workspace", "dealer", "is_active"], name="dealer_bank_active_idx"),
        ),
        migrations.CreateModel(
            name="DealerDisbursement",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("loan_application_reference", models.CharField(max_length=80)),
                ("invoice_number", models.CharField(max_length=80)),
                ("dealer_invoice_amount", models.DecimalField(decimal_places=2, max_digits=14)),
                ("approved_amount", models.DecimalField(decimal_places=2, max_digits=14)),
                ("disbursement_amount", models.DecimalField(decimal_places=2, max_digits=14)),
                ("payment_remarks", models.TextField(blank=True)),
                ("disbursement_reference", models.CharField(blank=True, max_length=100)),
                ("payment_provider", models.CharField(default="DEMO", max_length=40)),
                ("provider_transaction_id", models.CharField(blank=True, max_length=100)),
                ("idempotency_key", models.CharField(max_length=100)),
                ("payment_status", models.CharField(choices=[("DRAFT", "Draft"), ("BANK_DETAILS_PENDING", "Bank Details Pending"), ("BANK_DETAILS_VERIFIED", "Bank Details Verified"), ("PENDING_APPROVAL", "Pending Approval"), ("READY_FOR_DISBURSEMENT", "Ready for Disbursement"), ("PROCESSING", "Processing"), ("SUCCESS", "Success"), ("FAILED", "Failed"), ("REVERSED", "Reversed")], db_index=True, default="DRAFT", max_length=32)),
                ("initiated_by", models.CharField(max_length=80)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("completed_at", models.DateTimeField(blank=True, null=True)),
                ("dealer", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="lending.autodealer")),
                ("dealer_bank_account", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="disbursements", to="lending.dealerbankaccount")),
                ("loan_application", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="dealer_disbursements", to="lending.autoloanapplication")),
                ("workspace", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="lending.workspace")),
            ],
            options={"ordering": ["-created_at"]},
        ),
        migrations.AddConstraint(
            model_name="dealerdisbursement",
            constraint=models.UniqueConstraint(fields=("workspace", "idempotency_key"), name="dealer_disbursement_workspace_idem"),
        ),
    ]

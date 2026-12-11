from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("lending", "0035_applicationverification_email_otp"),
    ]

    operations = [
        migrations.AddField(
            model_name="loanapplicationverification",
            name="confirmation_email_pending",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="loanapplicationverification",
            name="confirmation_email_sent_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]

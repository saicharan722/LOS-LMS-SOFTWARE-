from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from .customer_notifications import queue_customer_email
from .models import (
    CustomerEmailNotification,
    Membership,
    Workspace,
)


@override_settings(
    DEMO_ENABLED=True,
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    EMAIL_HOST="mail.example.test",
    EMAIL_HOST_USER="smtp-test-user",
    EMAIL_HOST_PASSWORD="smtp-test-password",
    SMTP_FROM="POTLA Finance <no-reply@example.test>",
)
class CustomerEmailNotificationTests(TestCase):
    def setUp(self):
        mail.outbox.clear()
        self.api = APIClient()
        self.api.get("/")
        demo = self.api.post("/api/v1/auth/demo/", {}, format="json")
        self.assertEqual(demo.status_code, 200, demo.content)
        self.api.credentials(
            HTTP_AUTHORIZATION="Bearer " + demo.json()["access"]
        )
        self.workspace = Membership.objects.select_related("workspace").get(
            actor=demo.json()["data"]["me"]["id"]
        ).workspace
        self.customer = next(
            profile
            for profile in self.workspace.data["profiles"]
            if profile.get("role") == "Customer"
        )
        self.customer["email"] = "email-customer@example.test"
        self.workspace.save(update_fields=["data"])

    def test_customer_event_email_is_sent_once_and_records_status(self):
        self.workspace.demo = False
        self.workspace.save(update_fields=["demo"])
        context = {
            "application_reference": "APP-EMAIL-001",
            "approved_amount": "500000.00",
            "interest_rate": "9.000",
            "tenure_months": 60,
            "event_date": "17 December 2026",
        }

        with self.captureOnCommitCallbacks(execute=True):
            notification = queue_customer_email(
                workspace=self.workspace,
                recipient_actor=self.customer["id"],
                event_key="test-application-approved-001",
                event_type="application_approved",
                subject="POTLA FINANCE SOLUTIONS – Loan Application Approved",
                template_name="application_approved",
                context=context,
            )
            duplicate = queue_customer_email(
                workspace=self.workspace,
                recipient_actor=self.customer["id"],
                event_key="test-application-approved-001",
                event_type="application_approved",
                subject="POTLA FINANCE SOLUTIONS – Loan Application Approved",
                template_name="application_approved",
                context=context,
            )

        self.assertEqual(notification.pk, duplicate.pk)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.customer["email"]])
        self.assertIn("APP-EMAIL-001", mail.outbox[0].body)
        notification.refresh_from_db()
        self.assertEqual(notification.status, "sent")
        self.assertEqual(notification.attempts, 1)

    def test_failed_customer_email_can_be_retried_after_email_is_added(self):
        self.workspace.demo = False
        self.customer["email"] = ""
        self.workspace.save(update_fields=["demo", "data"])

        with self.captureOnCommitCallbacks(execute=True):
            notification = queue_customer_email(
                workspace=self.workspace,
                recipient_actor=self.customer["id"],
                event_key="test-application-approved-retry-001",
                event_type="application_approved",
                subject="POTLA FINANCE SOLUTIONS – Loan Application Approved",
                template_name="application_approved",
                context={"application_reference": "APP-RETRY-001"},
            )

        notification.refresh_from_db()
        self.assertEqual(notification.status, "failed")
        self.assertEqual(notification.last_error, "missing_email")
        self.assertFalse(mail.outbox)

        self.workspace.refresh_from_db()
        customer = next(
            profile
            for profile in self.workspace.data["profiles"]
            if profile["id"] == self.customer["id"]
        )
        customer["email"] = "email-customer@example.test"
        self.workspace.save(update_fields=["data"])
        call_command("retry_customer_emails")

        notification.refresh_from_db()
        self.assertEqual(notification.status, "sent")
        self.assertEqual(notification.attempts, 2)
        self.assertEqual(len(mail.outbox), 1)

    def test_legacy_credit_approval_emails_customer_after_commit(self):
        def switch_role(role):
            response = self.api.post(
                "/api/v1/workspace/role/", {"role": role}, format="json"
            )
            self.assertEqual(response.status_code, 200, response.content)
            self.api.credentials(
                HTTP_AUTHORIZATION="Bearer " + response.json()["access"]
            )
            return response.json()["data"]

        customer = switch_role("Customer")
        application = self.api.post(
            "/api/v1/applications/",
            {
                "product": customer["products"][0]["id"],
                "amount": 500000,
                "tenure": 60,
                "employment": "Salaried",
                "employer": "Email Notification Test Ltd",
                "income": 80000,
                "obligations": 1000,
                "propertyValue": 800000,
                "consent": True,
            },
            format="json",
        )
        self.assertEqual(application.status_code, 201, application.content)
        reference = application.json()["reference"]
        document = self.api.post(
            "/api/v1/documents/",
            {
                "app": reference,
                "category": "Identity proof",
                "file": SimpleUploadedFile(
                    "identity.pdf", b"%PDF-1.4 test", content_type="application/pdf"
                ),
            },
            format="multipart",
        )
        self.assertEqual(document.status_code, 201, document.content)
        document_id = document.json()["data"]["documents"][0]["id"]
        switch_role("Loan Officer")
        reviewed = self.api.post(
            f"/api/v1/documents/{document_id}/review/",
            {"status": "Verified", "note": "Identity evidence confirmed."},
            format="json",
        )
        self.assertEqual(reviewed.status_code, 200, reviewed.content)
        for _ in range(5):
            progressed = self.api.post(
                f"/api/v1/applications/{reference}/advance/",
                {
                    "score": 782,
                    "recommended": 450000,
                    "note": "Checks completed for credit review.",
                },
                format="json",
            )
            self.assertEqual(progressed.status_code, 200, progressed.content)
        switch_role("Credit Manager")
        self.workspace.demo = False
        self.workspace.save(update_fields=["demo"])
        with self.captureOnCommitCallbacks(execute=True):
            approved = self.api.post(
                f"/api/v1/applications/{reference}/decision/",
                {
                    "decision": "Approved",
                    "amount": 450000,
                    "rate": 8.75,
                    "tenure": 48,
                    "note": "Credit review completed.",
                },
                format="json",
            )

        self.assertEqual(approved.status_code, 200, approved.content)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.customer["email"]])
        self.assertIn(reference, mail.outbox[0].body)
        self.assertEqual(
            CustomerEmailNotification.objects.get(
                event_type="application_approved"
            ).status,
            "sent",
        )

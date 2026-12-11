import smtplib
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend",
    EMAIL_HOST="smtp.example.test",
    EMAIL_HOST_USER="smtp-test-user",
    EMAIL_HOST_PASSWORD="smtp-test-password",
    SMTP_FROM="POTLA FINANCE SOLUTIONS <no-reply@example.test>",
    SMTP_TEST_TO="test-recipient@example.test",
)
class TestSMTPEmailCommandTests(TestCase):
    @patch("lending.management.commands.test_smtp_email.EmailMessage.send", return_value=1)
    @patch("lending.management.commands.test_smtp_email.get_connection")
    def test_authenticates_and_sends_to_configured_test_recipient(
        self, get_connection, send
    ):
        output = StringIO()
        call_command("test_smtp_email", stdout=output)

        get_connection.return_value.open.assert_called_once_with()
        get_connection.return_value.close.assert_called_once_with()
        self.assertIn("SMTP authentication succeeded.", output.getvalue())
        self.assertIn("Test email sent to test-recipient@example.test.", output.getvalue())
        send.assert_called_once()

    @patch("lending.management.commands.test_smtp_email.get_connection")
    def test_reports_smtp_authentication_failure_without_secrets(self, get_connection):
        get_connection.return_value.open.side_effect = smtplib.SMTPAuthenticationError(
            535, b"authentication failed"
        )

        with self.assertRaisesMessage(
            CommandError, "SMTP authentication failed."
        ):
            call_command("test_smtp_email", stdout=StringIO())
        get_connection.return_value.close.assert_called_once_with()

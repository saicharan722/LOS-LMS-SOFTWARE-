import logging
import smtplib

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage, get_connection
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Authenticate with the configured SMTP server and send a test email."

    def add_arguments(self, parser):
        parser.add_argument(
            "--recipient",
            help="Test recipient; defaults to SMTP_TEST_TO.",
        )

    def handle(self, *args, **options):
        recipient = (options.get("recipient") or settings.SMTP_TEST_TO).strip()
        if not recipient:
            raise CommandError("Set SMTP_TEST_TO or provide --recipient.")
        try:
            validate_email(recipient)
        except ValidationError as exc:
            raise CommandError("The test recipient email address is invalid.") from exc

        if (
            settings.EMAIL_BACKEND != "django.core.mail.backends.smtp.EmailBackend"
            or not settings.EMAIL_HOST
            or not settings.EMAIL_HOST_USER
            or not settings.EMAIL_HOST_PASSWORD
            or not settings.SMTP_FROM
        ):
            raise CommandError(
                "SMTP is not fully configured. Set SMTP_HOST, SMTP_USER, "
                "SMTP_PASSWORD, and SMTP_FROM."
            )

        connection = get_connection(fail_silently=False)
        try:
            try:
                connection.open()
            except smtplib.SMTPAuthenticationError as exc:
                logger.error("SMTP authentication failed during the SMTP test command.")
                raise CommandError(
                    "SMTP authentication failed. Verify the configured account and app password."
                ) from exc
            except (smtplib.SMTPException, OSError) as exc:
                logger.error(
                    "SMTP connection failed during the SMTP test command; error_type=%s",
                    type(exc).__name__,
                )
                raise CommandError(
                    "Could not connect to the SMTP server. Check host, port, TLS, and network access."
                ) from exc

            self.stdout.write(self.style.SUCCESS("SMTP authentication succeeded."))
            message = EmailMessage(
                "POTLA FINANCE SOLUTIONS SMTP delivery test",
                "This test confirms that the configured SMTP service can deliver email.",
                settings.SMTP_FROM,
                [recipient],
                connection=connection,
            )
            if message.send(fail_silently=False) != 1:
                raise smtplib.SMTPException("SMTP accepted no recipient.")
        except smtplib.SMTPAuthenticationError as exc:
            logger.error("SMTP authentication failed while sending the SMTP test email.")
            raise CommandError(
                "SMTP authentication failed. Verify the configured account and app password."
            ) from exc
        except (smtplib.SMTPException, OSError) as exc:
            logger.error(
                "SMTP test email send failed; error_type=%s",
                type(exc).__name__,
            )
            raise CommandError(
                "SMTP authentication succeeded, but the test email could not be sent."
            ) from exc
        finally:
            try:
                connection.close()
            except (smtplib.SMTPException, OSError) as exc:
                logger.warning(
                    "SMTP connection close failed after test; error_type=%s",
                    type(exc).__name__,
                )

        self.stdout.write(self.style.SUCCESS(f"Test email sent to {recipient}."))

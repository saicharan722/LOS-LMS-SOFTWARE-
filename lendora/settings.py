"""Environment-based settings; PostgreSQL is the default database backend."""

import os
import secrets
from pathlib import Path
from urllib.parse import urlparse, unquote
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")
DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    if not DEBUG:
        raise RuntimeError("Set DJANGO_SECRET_KEY before production deployment.")
    key_file = BASE_DIR / ".local-secret"
    if not key_file.exists():
        key_file.write_text(secrets.token_urlsafe(64))
        key_file.chmod(0o600)
    SECRET_KEY = key_file.read_text().strip()
ALLOWED_HOSTS = [
    x.strip()
    for x in os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,testserver").split(",")
    if x.strip()
]
CSRF_TRUSTED_ORIGINS = [
    x for x in os.environ.get("DJANGO_CSRF_ORIGINS", "").split(",") if x
]
CORS_ALLOWED_ORIGINS = [
    x.strip()
    for x in os.environ.get("DJANGO_CORS_ORIGINS", "").split(",")
    if x.strip()
]
CORS_ALLOW_CREDENTIALS = True
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
    "corsheaders",
    "lending",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "lendora.urls"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]
WSGI_APPLICATION = "lendora.wsgi.application"
database_url = os.environ.get("DATABASE_URL", "").strip()
db_engine = os.environ.get(
   "DB_ENGINE", "django.db.backends.postgresql"
).strip()
if database_url:
   parsed_database_url = urlparse(database_url)
   if parsed_database_url.scheme not in ("postgres", "postgresql"):
       raise ValueError("DATABASE_URL must be a PostgreSQL connection URL")
   db_engine = "django.db.backends.postgresql"

if db_engine == "django.db.backends.postgresql":
   if database_url:
       db_name = unquote(parsed_database_url.path.lstrip("/"))
       db_user = unquote(parsed_database_url.username or "")
       db_password = unquote(parsed_database_url.password or "")
       db_host = parsed_database_url.hostname or ""
       db_port = str(parsed_database_url.port or 5432)
   else:
       db_name = os.environ.get("DB_NAME", "potla_los_lms").strip()
       db_user = os.environ.get("DB_USER", "potla_admin").strip()
       db_password = os.environ.get("DB_PASSWORD", "")
       db_host = os.environ.get("DB_HOST", "127.0.0.1").strip()
       db_port = os.environ.get("DB_PORT", "5432").strip()

   connect_timeout = int(os.environ.get("DB_CONNECT_TIMEOUT", "10"))
   connection_options = {
       "connect_timeout": connect_timeout,
       "application_name": "potla-los-lms",
       "sslmode": os.environ.get(
           "DB_SSLMODE", "prefer" if DEBUG else "require"
       ).strip(),
   }
   DATABASES = {
       "default": {
           "ENGINE": db_engine,
           "NAME": db_name,
           "USER": db_user,
           "PASSWORD": db_password,
           "HOST": db_host,
           "PORT": db_port,
           "CONN_MAX_AGE": int(os.environ.get("DB_CONN_MAX_AGE", "60")),
           "CONN_HEALTH_CHECKS": True,
           "OPTIONS": connection_options,
       }
   }
elif db_engine == "django.db.backends.sqlite3":
   DATABASES = {
       "default": {
           "ENGINE": db_engine,
           "NAME": os.environ.get(
               "DB_NAME", str(BASE_DIR / "local.sqlite3")
           ),
           "OPTIONS": {"timeout": int(os.environ.get("DB_CONNECT_TIMEOUT", "10"))},
       }
   }
else:
   raise ValueError(
       "DB_ENGINE must be django.db.backends.postgresql or "
       "django.db.backends.sqlite3."
   )
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 10},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
]
LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True
STATIC_URL = "/assets/"
STATIC_ROOT = BASE_DIR / "collected-static"
STATICFILES_DIRS = [BASE_DIR / "static"]
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
SESSION_COOKIE_AGE = 43200
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
SECURE_SSL_REDIRECT = not DEBUG
SECURE_HSTS_SECONDS = 31536000 if not DEBUG else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = not DEBUG
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
DATA_UPLOAD_MAX_MEMORY_SIZE = 4400000
EMAIL_BACKEND = os.environ.get(
    "EMAIL_BACKEND", "django.core.mail.backends.smtp.EmailBackend"
)
EMAIL_HOST = os.environ.get("EMAIL_HOST", os.environ.get("SMTP_HOST", ""))
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", os.environ.get("SMTP_PORT", "587")))
EMAIL_HOST_USER = os.environ.get(
    "EMAIL_HOST_USER", os.environ.get("SMTP_USER", "")
)
EMAIL_HOST_PASSWORD = os.environ.get(
    "EMAIL_HOST_PASSWORD", os.environ.get("SMTP_PASSWORD", "")
)
EMAIL_USE_TLS = os.environ.get(
    "EMAIL_USE_TLS", os.environ.get("SMTP_TLS", "1" if EMAIL_PORT == 587 else "0")
) == "1"
EMAIL_USE_SSL = os.environ.get(
    "EMAIL_USE_SSL",
    os.environ.get("SMTP_SSL", "1" if EMAIL_PORT == 465 else "0"),
) == "1"
if EMAIL_USE_TLS and EMAIL_USE_SSL:
    raise ValueError("Configure SMTP_TLS or SMTP_SSL, not both.")
EMAIL_TIMEOUT = int(os.environ.get("SMTP_TIMEOUT", "15"))
SMTP_FROM = os.environ.get(
    "SMTP_FROM", os.environ.get("DEFAULT_FROM_EMAIL", "")
).strip() or EMAIL_HOST_USER
DEFAULT_FROM_EMAIL = SMTP_FROM or "POTLA FINANCE SOLUTIONS <no-reply@potla.example>"
SMTP_TEST_TO = os.environ.get("SMTP_TEST_TO", "").strip()
TWILIO_ACCOUNT_SID = os.environ.get("TWILIO_ACCOUNT_SID", "").strip()
TWILIO_AUTH_TOKEN = os.environ.get("TWILIO_AUTH_TOKEN", "").strip()
TWILIO_VERIFY_SERVICE_SID = os.environ.get(
    "TWILIO_VERIFY_SERVICE_SID", ""
).strip()
SENDGRID_API_KEY = os.environ.get("SENDGRID_API_KEY", "").strip()
SENDGRID_TEMPLATE_ID = os.environ.get("SENDGRID_TEMPLATE_ID", "").strip()
SENDGRID_FROM_EMAIL = os.environ.get("SENDGRID_FROM_EMAIL", "").strip()
OTP_PROVIDER = os.environ.get("OTP_PROVIDER", "auto").strip().lower()
if OTP_PROVIDER not in {"auto", "twilio", "development"}:
    raise RuntimeError("OTP_PROVIDER must be auto, twilio, or development.")
POTLA_CUSTOMER_SUPPORT = os.environ.get(
    "POTLA_CUSTOMER_SUPPORT", "Contact Customer Support through the Customer Portal"
).strip()
POTLA_OFFICIAL_EMAIL = os.environ.get("POTLA_OFFICIAL_EMAIL", "").strip()
REQUIRE_EMAIL_MFA = os.environ.get("REQUIRE_EMAIL_MFA", "0") == "1"
PAN_LOOKUP_KEY = os.environ.get("PAN_LOOKUP_KEY", "")
if not DEBUG and not PAN_LOOKUP_KEY:
    raise RuntimeError("Set PAN_LOOKUP_KEY before production deployment.")
DEMO_ENABLED = os.environ.get("LENDORA_DEMO_ENABLED", "1") == "1"
DEMO_PAYMENTS_ENABLED = os.environ.get(
    "LENDORA_DEMO_PAYMENTS_ENABLED", "1" if DEBUG else "0"
) == "1"
DEMO_PAYMENT_OUTCOME = os.environ.get("LENDORA_DEMO_PAYMENT_OUTCOME", "SUCCESS").upper()
DEMO_PAYMENT_REFRESH_OUTCOME = os.environ.get(
    "LENDORA_DEMO_PAYMENT_REFRESH_OUTCOME", "SUCCESS"
).upper()
DEMO_LMS_ENABLED = os.environ.get("LENDORA_DEMO_LMS_ENABLED", "0") == "1"

RAZORPAY_MODE = os.environ.get("RAZORPAY_MODE", "test").strip().lower()
if RAZORPAY_MODE not in {"test", "live"}:
    raise RuntimeError("RAZORPAY_MODE must be test or live.")
RAZORPAY_KEY_ID = os.environ.get("RAZORPAY_KEY_ID", "").strip()
RAZORPAY_KEY_SECRET = os.environ.get("RAZORPAY_KEY_SECRET", "").strip()
RAZORPAY_WEBHOOK_SECRET = os.environ.get("RAZORPAY_WEBHOOK_SECRET", "").strip()
if RAZORPAY_MODE == "live" and not DEBUG:
    if not RAZORPAY_KEY_ID or not RAZORPAY_KEY_SECRET or not RAZORPAY_WEBHOOK_SECRET:
        raise RuntimeError(
            "Configure RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET, and "
            "RAZORPAY_WEBHOOK_SECRET before live payments."
        )

RAZORPAYX_MODE = os.environ.get("RAZORPAYX_MODE", "test").strip().lower()
if RAZORPAYX_MODE not in {"test", "live"}:
    raise RuntimeError("RAZORPAYX_MODE must be test or live.")
RAZORPAYX_KEY_ID = os.environ.get("RAZORPAYX_KEY_ID", "").strip()
RAZORPAYX_KEY_SECRET = os.environ.get("RAZORPAYX_KEY_SECRET", "").strip()
RAZORPAYX_ACCOUNT_NUMBER = os.environ.get("RAZORPAYX_ACCOUNT_NUMBER", "").strip()
RAZORPAYX_WEBHOOK_SECRET = os.environ.get("RAZORPAYX_WEBHOOK_SECRET", "").strip()
if RAZORPAYX_MODE == "live" and not DEBUG:
    if not all(
        (
            RAZORPAYX_KEY_ID,
            RAZORPAYX_KEY_SECRET,
            RAZORPAYX_ACCOUNT_NUMBER,
            RAZORPAYX_WEBHOOK_SECRET,
        )
    ):
        raise RuntimeError(
            "Configure all RAZORPAYX credentials before live payouts."
        )


SANDBOX_BASE_URL = os.environ.get(
    "SANDBOX_BASE_URL", "https://test-api.sandbox.co.in"
).strip().rstrip("/")
SANDBOX_API_KEY = os.environ.get("SANDBOX_API_KEY", "").strip()
SANDBOX_API_SECRET = os.environ.get("SANDBOX_API_SECRET", "").strip()
SANDBOX_API_TIMEOUT = float(os.environ.get("SANDBOX_API_TIMEOUT", "10"))
SANDBOX_API_VERSION = os.environ.get("SANDBOX_API_VERSION", "1.0.0").strip()
if not 0 < SANDBOX_API_TIMEOUT <= 60:
    raise ValueError("SANDBOX_API_TIMEOUT must be greater than 0 and at most 60.")


# The browser holds its short-lived access token only in memory.
from datetime import timedelta
import hashlib

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "lending.rest.tokens.WorkspaceJWTAuthentication"
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_THROTTLE_CLASSES": ["rest_framework.throttling.ScopedRateThrottle"],
    "DEFAULT_THROTTLE_RATES": {
        "entry": "60/min",
        "login": "30/min",
        "api": "240/min",
        "pan_check": "5/min",
        "pan_verify": "5/min",
        "kyc_verify": "5/min",
        "application_otp": "10/min",
        "contact_otp": "10/min",
    },
    "EXCEPTION_HANDLER": "lending.rest.errors.exception_handler",
    "UNAUTHENTICATED_USER": None,
}
SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=5),
    "REFRESH_TOKEN_LIFETIME": timedelta(hours=12),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "ALGORITHM": "HS256",
    "ISSUER": "lendora-lending",
    "AUDIENCE": "lendora-workspace",
    "SIGNING_KEY": os.environ.get("JWT_SIGNING_KEY")
    or hashlib.sha256(("lendora-jwt:" + SECRET_KEY).encode()).hexdigest(),
    "CHECK_REVOKE_TOKEN": True,
    "UPDATE_LAST_LOGIN": False,
}
JWT_COOKIE_SECURE = (
    os.environ.get("LENDORA_SECURE_COOKIES", "0" if DEBUG else "1") == "1"
)
REFRESH_COOKIE = "lendora_refresh"
LEGACY_API_ENABLED = os.environ.get("LENDORA_LEGACY_API", "0") == "1"

# Django's default PBKDF2 remains the writer. This final hasher reads imported hashes only.
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.BCryptSHA256PasswordHasher",
    "django.contrib.auth.hashers.ScryptPasswordHasher",
    "lending.passwords.ImportedScryptHasher",
]

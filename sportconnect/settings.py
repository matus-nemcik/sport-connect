"""Django settings for SportConnect.

Values that differ between a laptop and the deployed server come from
environment variables (or a local .env file, which is never committed).
"""
import os
from pathlib import Path

import dj_database_url
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env_bool(name, default=False):
    return os.environ.get(name, str(default)).lower() in ("1", "true", "yes", "on")


def env_list(name, default=""):
    return [v.strip() for v in os.environ.get(name, default).split(",") if v.strip()]


DEBUG = env_bool("DJANGO_DEBUG", True)
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-insecure-key-change-me")
if not DEBUG and SECRET_KEY.startswith("dev-only"):
    raise RuntimeError("Set DJANGO_SECRET_KEY in production.")

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")
# Render sets this automatically for the service's public hostname.
if os.environ.get("RENDER_EXTERNAL_HOSTNAME"):
    host = os.environ["RENDER_EXTERNAL_HOSTNAME"]
    ALLOWED_HOSTS.append(host)
    CSRF_TRUSTED_ORIGINS.append(f"https://{host}")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "whitenoise.runserver_nostatic",
    "django.contrib.staticfiles",
    "accounts",
    "matches",
    "communities",
    "friends",
    "notifications",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "sportconnect.variants.VariantMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "sportconnect.urls"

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
                "sportconnect.context_processors.footer",
                "sportconnect.variants.context",
                "notifications.context.badges",
            ],
        },
    },
]

WSGI_APPLICATION = "sportconnect.wsgi.application"

DATABASES = {
    "default": dj_database_url.config(
        default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}",
        conn_max_age=600,
        # Neon suspends an idle database after 5 minutes and closes its connections.
        # Check a kept-open connection before reusing it instead of failing with a 500.
        conn_health_checks=True,
    )
}

AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "matches:list"
LOGOUT_REDIRECT_URL = "login"

LANGUAGE_CODE = "en-gb"
TIME_ZONE = "Europe/Bratislava"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
            if DEBUG
            else "whitenoise.storage.CompressedManifestStaticFilesStorage"
        )
    },
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True

# --- Match data (football-data.org) ---------------------------------------
FOOTBALL_DATA_TOKEN = os.environ.get("FOOTBALL_DATA_TOKEN", "")
# Competition codes from the free tier, see https://www.football-data.org/coverage
FOOTBALL_COMPETITIONS = env_list("FOOTBALL_COMPETITIONS", "PL,PD,SA,BL1,FL1,CL")
# Refresh matches at most this often when someone opens the match list.
FOOTBALL_SYNC_MINUTES = int(os.environ.get("FOOTBALL_SYNC_MINUTES", "30"))
FOOTBALL_SYNC_ON_REQUEST = env_bool("FOOTBALL_SYNC_ON_REQUEST", bool(FOOTBALL_DATA_TOKEN))

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {
        "matches": {"handlers": ["console"], "level": "INFO"},
        # Print tracebacks of server errors to the Render logs.
        "django.request": {"handlers": ["console"], "level": "ERROR", "propagate": False},
    },
}

# --- Footer / about ---------------------------------------------------------
APP_VERSION = "1.2"
REPO_URL = "https://github.com/matus-nemcik/sport-connect"
COURSE_NAME = "Web Design Technology and Methodology 2026"
COURSE_URL = os.environ.get("COURSE_URL", "")  # optional link to the course page
CONTACT_EMAIL = os.environ.get("CONTACT_EMAIL", "")  # optional; without it the footer links to GitHub issues
TEAM = ["Peter Duška", "Radoslav Dujava", "Matúš Nemčík"]

# Never call the external API from automated tests.
import sys  # noqa: E402

if len(sys.argv) > 1 and sys.argv[1] == "test":
    FOOTBALL_SYNC_ON_REQUEST = False

# --- Round 3: version A (social network) / version B (notifications) ---------
# off = original app, a = version A, b = version B. Moderators switch with /variant/<x>/.
APP_VARIANT = os.environ.get("APP_VARIANT", "off").lower()

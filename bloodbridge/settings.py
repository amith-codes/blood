"""Django settings for BloodBridge.

All tunable matching behaviour lives in the ELIGIBILITY_RULES and MATCHING
dicts at the bottom of this file so judges/operators can change policy in
one place.
"""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env_bool(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


SECRET_KEY = os.getenv("SECRET_KEY", "dev-insecure-key-change-me")
DEBUG = env_bool("DEBUG", True)
ALLOWED_HOSTS = [h.strip() for h in os.getenv("ALLOWED_HOSTS", "127.0.0.1,localhost").split(",") if h.strip()]
DEMO_MODE = env_bool("DEMO_MODE", True)

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "apps.accounts",
    "apps.donors",
    "apps.hospitals",
    "apps.requests",
    "apps.matching",
    "apps.notifications",
    "apps.analytics",
    "apps.simulator",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "bloodbridge.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.accounts.context_processors.app_context",
            ],
        },
    },
]

WSGI_APPLICATION = "bloodbridge.wsgi.application"

# SQLite for development. Models keep lat/lng as plain floats accessed only via
# apps.matching.geo, so moving to PostGIS (django.contrib.gis PointField) is a
# contained change.
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
        "OPTIONS": {"timeout": 20},
    }
}

AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
]
LOGIN_URL = "accounts:login"  # routes to the donor or staff sign-in based on ?next=
LOGIN_REDIRECT_URL = "accounts:home"
LOGOUT_REDIRECT_URL = "landing"
# Stale forms (e.g. after signing in in another tab) get a friendly page instead of the raw 403.
CSRF_FAILURE_VIEW = "apps.accounts.views.csrf_failure"

LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {
        "bloodbridge": {"handlers": ["console"], "level": "INFO"},
    },
}

# ---------------------------------------------------------------------------
# Notification providers. "mock" implementations log instead of sending.
# ---------------------------------------------------------------------------
NOTIFICATION_PROVIDERS = {
    "SMS": os.getenv("SMS_PROVIDER", "mock"),
    "VOICE": os.getenv("VOICE_PROVIDER", "mock"),
    "RELAY": os.getenv("RELAY_PROVIDER", "mock"),
}

# ---------------------------------------------------------------------------
# Eligibility pre-screening policy. This is NOT a medical decision: final
# suitability is always determined by authorised staff at the donation site.
# ---------------------------------------------------------------------------
ELIGIBILITY_RULES = {
    "MIN_AGE": 18,
    "MAX_AGE": 65,
    "MIN_WEIGHT_KG": 45,
    # Minimum days between donations, keyed by sex then by component.
    "MIN_GAP_DAYS": {
        "M": {"WHOLE_BLOOD": 90, "RED_CELLS": 90, "PLATELETS": 14, "PLASMA": 14},
        "F": {"WHOLE_BLOOD": 120, "RED_CELLS": 120, "PLATELETS": 14, "PLASMA": 14},
    },
    # Fatigue protection: do not page the same donor more often than this.
    "PAGING_COOLDOWN_HOURS": 12,
    "REQUIRE_CONSENT": True,
}

# ---------------------------------------------------------------------------
# Matching / orchestration knobs.
# ---------------------------------------------------------------------------
MATCHING = {
    "SAFETY_FACTOR": 1.5,
    "DEFAULT_RADIUS_KM": 12.0,
    "RADIUS_STEPS_KM": [12.0, 20.0, 30.0, 45.0],
    "MAX_WAVE_SIZE": 25,
    "MAX_WAVES": 6,
    # Seconds (simulated in demo) between re-evaluations of an active request.
    "REEVALUATE_EVERY_S": int(os.getenv("ORCHESTRATOR_INTERVAL_S", "90")),
    # Seconds a paged donor has to reply before being marked NO_RESPONSE.
    "RESPONSE_TIMEOUT_S": 600,
    "ROAD_FACTOR": 1.4,
    "RARE_MIN_ELIGIBLE": 8,
    "GEOHASH_PRECISION": 6,
    "OTP_TTL_MINUTES": 10,
    "PURGE_AFTER_HOURS": 24,
}

ML_ARTIFACT_DIR = BASE_DIR / "apps" / "matching" / "ml_artifacts"

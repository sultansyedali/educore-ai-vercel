import os
from pathlib import Path
BASE_DIR = Path(__file__).resolve().parent.parent
try:
    from dotenv import load_dotenv; load_dotenv(BASE_DIR/".env")
except Exception: pass
SECRET_KEY = os.environ.get("EDUCORE_SECRET_KEY") or os.environ.get("DJANGO_SECRET_KEY","local-demo-insecure-key-change-in-production")
DEBUG = (os.environ.get("EDUCORE_DEBUG") or os.environ.get("DJANGO_DEBUG","1")) == "1"
ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS","127.0.0.1,localhost,testserver").split(",")
INSTALLED_APPS = ["django.contrib.admin","django.contrib.auth","django.contrib.contenttypes","django.contrib.sessions","django.contrib.messages","django.contrib.staticfiles","django.contrib.humanize","rest_framework","drf_spectacular","core"]
MIDDLEWARE = ["core.middleware.BootstrapMiddleware","core.middleware.LegacyPortalRedirectMiddleware","django.middleware.security.SecurityMiddleware","django.contrib.sessions.middleware.SessionMiddleware","django.middleware.common.CommonMiddleware","django.middleware.csrf.CsrfViewMiddleware","django.contrib.auth.middleware.AuthenticationMiddleware","django.contrib.messages.middleware.MessageMiddleware","django.middleware.clickjacking.XFrameOptionsMiddleware"]
ROOT_URLCONF = "educore.urls"
TEMPLATES = [{"BACKEND":"django.template.backends.django.DjangoTemplates","DIRS":[],"APP_DIRS":True,"OPTIONS":{"context_processors":["django.template.context_processors.request","django.contrib.auth.context_processors.auth","django.contrib.messages.context_processors.messages"]}}]
WSGI_APPLICATION = "educore.wsgi.application"
db_url = os.environ.get("DATABASE_URL","")
if db_url.startswith("postgres"):
    # Permanent PostgreSQL (e.g. Neon) when DATABASE_URL is set. Parsed
    # manually to keep deps light; SSL honoured from the URL query string.
    from urllib.parse import urlparse, parse_qs, unquote
    u = urlparse(db_url)
    _q = parse_qs(u.query)
    # Sirf woh query params aage bhejo jo psycopg/libpq samajhta hai.
    # Neon pooled string mein sslmode=require aur channel_binding=require
    # hota hai; psycopg 3 dono support karta hai (verify kiya gaya).
    # Na-maloom params (masalan pgbouncer=true) chhor do, warna psycopg
    # connection par error dega.
    _opts = {k: _q[k][0] for k in
             ("sslmode", "channel_binding", "connect_timeout",
              "application_name", "sslrootcert", "sslcert", "sslkey",
              "target_session_attrs")
             if _q.get(k)}
    _opts["prepare_threshold"] = None  # PgBouncer transaction pooling par prepared statements toot-te hain
    if "sslmode" not in _opts and u.hostname and u.hostname not in ("localhost","127.0.0.1"):
        _opts["sslmode"] = "require"
    DATABASES = {"default":{"ENGINE":"django.db.backends.postgresql","NAME":u.path.lstrip("/"),
        "USER":unquote(u.username or ""),"PASSWORD":unquote(u.password or ""),
        "HOST":u.hostname,"PORT":u.port or 5432,
        "CONN_MAX_AGE":0,"OPTIONS":_opts}}  # serverless: no pooled conn held open
else:
    DATABASES = {"default":{"ENGINE":"django.db.backends.sqlite3","NAME":BASE_DIR/"db.sqlite3"}}
AUTH_PASSWORD_VALIDATORS = [{"NAME":"django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},{"NAME":"django.contrib.auth.password_validation.MinimumLengthValidator","OPTIONS":{"min_length":10}},{"NAME":"django.contrib.auth.password_validation.CommonPasswordValidator"},{"NAME":"django.contrib.auth.password_validation.NumericPasswordValidator"}]
PASSWORD_HASHERS = ["django.contrib.auth.hashers.PBKDF2PasswordHasher","django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher"]
LANGUAGE_CODE="en-us"; TIME_ZONE="Asia/Karachi"; USE_I18N=True; USE_TZ=True
STATIC_URL="static/"; DEFAULT_AUTO_FIELD="django.db.models.BigAutoField"
# Security headers (section 11 baseline)
SECURE_CONTENT_TYPE_NOSNIFF=True; SECURE_REFERRER_POLICY="same-origin"; X_FRAME_OPTIONS="DENY"
SESSION_COOKIE_HTTPONLY=True; CSRF_COOKIE_HTTPONLY=False
SESSION_COOKIE_AGE=8*60*60  # one school day
SESSION_SAVE_EVERY_REQUEST=False
CSRF_FAILURE_VIEW="core.views.csrf_failure"
SESSION_COOKIE_SAMESITE="Lax"; CSRF_COOKIE_SAMESITE="Lax"
LOGIN_URL="/login/"; LOGIN_REDIRECT_URL="/"
if not DEBUG:
    SECURE_SSL_REDIRECT=True; SESSION_COOKIE_SECURE=True; CSRF_COOKIE_SECURE=True; SECURE_HSTS_SECONDS=31536000
REST_FRAMEWORK = {
 "DEFAULT_AUTHENTICATION_CLASSES":["rest_framework.authentication.SessionAuthentication","rest_framework.authentication.BasicAuthentication"],
 "DEFAULT_PERMISSION_CLASSES":["rest_framework.permissions.IsAuthenticated"],
 "DEFAULT_PAGINATION_CLASS":"rest_framework.pagination.PageNumberPagination","PAGE_SIZE":20,
 "DEFAULT_FILTER_BACKENDS":["rest_framework.filters.SearchFilter","rest_framework.filters.OrderingFilter"],
 "DEFAULT_SCHEMA_CLASS":"drf_spectacular.openapi.AutoSchema",
 "DEFAULT_THROTTLE_CLASSES":["rest_framework.throttling.ScopedRateThrottle"],
 "DEFAULT_THROTTLE_RATES":{"login":"5/min","anon":"60/min","user":"600/min"},
}
SPECTACULAR_SETTINGS={"TITLE":"EduCore AI Pilot API","DESCRIPTION":"Multi-tenant school ERP pilot API (local, confidential).","VERSION":"1.0.0"}

# Email (subscription reminders): asal email tabhi jayegi jab EMAIL_HOST env
# set ho. Warna reminders "queued" record bante hain, jhoota "sent" nahi.
EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = os.environ.get("EMAIL_USE_TLS", "1") == "1"
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "EduCore AI <no-reply@educore.local>")

# --- Vercel deployment overrides (deploy copy only; main project untouched) ---
if os.environ.get("EDUCORE_VERCEL") or os.environ.get("VERCEL"):
    if not os.environ.get("DATABASE_URL"):
        # Fallback only until permanent PostgreSQL (Neon) is connected:
        # ephemeral SQLite in /tmp, seeded on cold start by wsgi bootstrap.
        DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": "/tmp/db.sqlite3"}}
    STATIC_ROOT = BASE_DIR / "staticfiles"
    _csrf_origins = os.environ.get("EDUCORE_CSRF_ORIGINS", "")
    if _csrf_origins:
        CSRF_TRUSTED_ORIGINS = [o.strip() for o in _csrf_origins.split(",") if o.strip()]
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    USE_X_FORWARDED_HOST = True

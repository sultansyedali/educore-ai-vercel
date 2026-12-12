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
MIDDLEWARE = ["django.middleware.security.SecurityMiddleware","django.contrib.sessions.middleware.SessionMiddleware","django.middleware.common.CommonMiddleware","django.middleware.csrf.CsrfViewMiddleware","django.contrib.auth.middleware.AuthenticationMiddleware","django.contrib.messages.middleware.MessageMiddleware","django.middleware.clickjacking.XFrameOptionsMiddleware"]
ROOT_URLCONF = "educore.urls"
TEMPLATES = [{"BACKEND":"django.template.backends.django.DjangoTemplates","DIRS":[],"APP_DIRS":True,"OPTIONS":{"context_processors":["django.template.context_processors.request","django.contrib.auth.context_processors.auth","django.contrib.messages.context_processors.messages"]}}]
WSGI_APPLICATION = "educore.wsgi.application"
db_url = os.environ.get("DATABASE_URL","")
if db_url.startswith("postgres"):
    # PostgreSQL-ready config (psycopg). Parsed manually to keep deps light.
    from urllib.parse import urlparse
    u = urlparse(db_url)
    DATABASES = {"default":{"ENGINE":"django.db.backends.postgresql","NAME":u.path.lstrip("/"),"USER":u.username,"PASSWORD":u.password,"HOST":u.hostname,"PORT":u.port or 5432}}
else:
    DATABASES = {"default":{"ENGINE":"django.db.backends.sqlite3","NAME":BASE_DIR/"db.sqlite3"}}
AUTH_PASSWORD_VALIDATORS = [{"NAME":"django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},{"NAME":"django.contrib.auth.password_validation.MinimumLengthValidator","OPTIONS":{"min_length":10}},{"NAME":"django.contrib.auth.password_validation.CommonPasswordValidator"},{"NAME":"django.contrib.auth.password_validation.NumericPasswordValidator"}]
PASSWORD_HASHERS = ["django.contrib.auth.hashers.PBKDF2PasswordHasher","django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher"]
LANGUAGE_CODE="en-us"; TIME_ZONE="Asia/Karachi"; USE_I18N=True; USE_TZ=True
STATIC_URL="static/"; DEFAULT_AUTO_FIELD="django.db.models.BigAutoField"
# Security headers (section 11 baseline)
SECURE_CONTENT_TYPE_NOSNIFF=True; SECURE_REFERRER_POLICY="same-origin"; X_FRAME_OPTIONS="DENY"
SESSION_COOKIE_HTTPONLY=True; CSRF_COOKIE_HTTPONLY=False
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

# --- Vercel deployment overrides (deploy copy only; main project untouched) ---
if os.environ.get("EDUCORE_VERCEL"):
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": "/tmp/db.sqlite3"}}
    STATIC_ROOT = BASE_DIR / "staticfiles"
    _csrf_origins = os.environ.get("EDUCORE_CSRF_ORIGINS", "")
    if _csrf_origins:
        CSRF_TRUSTED_ORIGINS = [o.strip() for o in _csrf_origins.split(",") if o.strip()]
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    USE_X_FORWARDED_HOST = True

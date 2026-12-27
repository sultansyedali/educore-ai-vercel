import os

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "educore.settings")

from django.core.wsgi import get_wsgi_application

application = get_wsgi_application()


def _bootstrap_db():
    """Cold-start bootstrap, DATABASE_URL ho ya na ho (core/bootstrap.py).

    - Bina DATABASE_URL: ephemeral /tmp SQLite, migrate + seed har nayi
      instance par.
    - DATABASE_URL (Neon PostgreSQL): pehle cold start par khaali DB mein
      migrate + ek dafa seed; us ke baad sirf migrate check (nayi
      migrations khud lag jati hain), seed kabhi dobara nahi taake
      permanent data reset na ho.
    """
    try:
        from core.bootstrap import ensure_database

        ensure_database()
    except Exception:
        # Bootstrap failure par poori function import par na giray;
        # app DB errors per-request dikha degi. Marker nahi bana, is liye
        # agli cold start par dobara koshish hogi.
        pass


if os.environ.get("EDUCORE_VERCEL"):
    _bootstrap_db()

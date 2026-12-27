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
        # Bootstrap failure par poori function import par na giray,
        # LEKIN khamoshi se bhi na niglo: asal wajah traceback ke saath
        # Vercel runtime log mein jaye. Marker nahi bana, is liye
        # middleware pehli request par dobara koshish karega.
        import sys
        import traceback

        print(
            "[educore-bootstrap] import-time bootstrap FAILED",
            file=sys.stderr,
            flush=True,
        )
        traceback.print_exc()


# EDUCORE_VERCEL dashboard env hai; VERCEL Vercel khud har deployment
# mein lagata hai. Dono mein se koi bhi ho to bootstrap chalao, taake
# env var bhoolne par site khaali DB par 500 na de.
if os.environ.get("EDUCORE_VERCEL") or os.environ.get("VERCEL"):
    _bootstrap_db()

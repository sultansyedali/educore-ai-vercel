"""Cold-start database bootstrap (Vercel serverless).

Do halatein hain:
1. DATABASE_URL nahi (ephemeral /tmp SQLite): har nayi instance khaali DB
   se shuru hoti hai, migrate + demo seed lazmi hai.
2. DATABASE_URL hai (Neon PostgreSQL, permanent): pehli dafa DB khaali
   hoga, tables banani hongi aur demo seed ek dafa chalega. Us ke baad
   data permanent hai — Ali ki tabdeelian kabhi reset nahi honi chahiyein.

Tareeqa (har cold start, marker file sirf per-instance shortcut hai):
- PostgreSQL par advisory lock lo taake do instances ek saath
  migrate/seed na karein. (Neon pooled endpoint par session lock
  best-effort hai, is liye seed idempotent hai aur race par retry bhi hai.)
- `migrate` hamesha chalao: Django khud check karta hai, agar saari
  migrations lagi hui hain to ye no-op hai. Isi liye nayi migration
  naye deploy ke pehle cold start par khud lag jati hai.
- `seed_demo` sirf tab chalao jab DB waqai khaali ho. Faisla DB se hota
  hai, marker file se nahi: seed mukammal honay par DB mein ek sentinel
  group ban jata hai. Sentinel ho, ya pehle se users+tenants maujood hon
  (permanent data), to seed kabhi dobara nahi chalta — chahe demo users
  baad mein delete hi kyun na kar diye jayen.
"""
import os
from contextlib import contextmanager

from django.core.management import call_command
from django.db import connection

MARKER_PATH = "/tmp/.educore_bootstrapped"
LOCK_PATH = "/tmp/educore_bootstrap.lock"
SENTINEL_GROUP = "__educore_seeded__"
ADVISORY_LOCK_KEY = 20261227  # EduCore bootstrap ke liye makhsoos number


@contextmanager
def _postgres_advisory_lock():
    """PostgreSQL par session advisory lock; SQLite par kuch nahi."""
    if connection.vendor != "postgresql":
        yield
        return
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_lock(%s)", [ADVISORY_LOCK_KEY])
    try:
        yield
    finally:
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_unlock(%s)", [ADVISORY_LOCK_KEY])
        except Exception:
            pass  # connection band honay par lock khud chhoot jata hai


def _seed_needed():
    """True sirf jab DB khaali ho (pehli dafa). Permanent data ho to False."""
    from django.contrib.auth.models import Group, User

    from . import models as m

    if Group.objects.filter(name=SENTINEL_GROUP).exists():
        return False
    if User.objects.exists() and m.Tenant.objects.exists():
        # Data pehle se hai (masalan sentinel se pehle ka setup): seed mat
        # chalao, sentinel laga do taake aindah check fori ho.
        Group.objects.get_or_create(name=SENTINEL_GROUP)
        return False
    return True


def _mark_seeded():
    from django.contrib.auth.models import Group

    Group.objects.get_or_create(name=SENTINEL_GROUP)


def ensure_database(marker_path=MARKER_PATH):
    """Migrate (hamesha, no-op agar current) + seed (sirf khaali DB par).

    Returns dict: {"migrated": bool, "seeded": bool, "skipped": bool}
    """
    if os.path.exists(marker_path):
        return {"migrated": False, "seeded": False, "skipped": True}
    import fcntl

    with open(LOCK_PATH, "w") as lock_fh:
        fcntl.flock(lock_fh, fcntl.LOCK_EX)
        if os.path.exists(marker_path):
            return {"migrated": False, "seeded": False, "skipped": True}
        with _postgres_advisory_lock():
            call_command("migrate", run_syncdb=True, verbosity=0, interactive=False)
            seeded = False
            if _seed_needed():
                try:
                    call_command("seed_demo", verbosity=0)
                except Exception:
                    # Doosri instance ne race jeet li ho sakti hai; agar
                    # data aa gaya hai to theek, warna asal error uthao.
                    if _seed_needed():
                        raise
                else:
                    _mark_seeded()
                seeded = True
        with open(marker_path, "w") as fh:
            fh.write("ok")
        return {"migrated": True, "seeded": seeded, "skipped": False}

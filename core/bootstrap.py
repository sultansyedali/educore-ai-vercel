"""Cold-start database bootstrap (Vercel serverless).

Do halatein hain:
1. DATABASE_URL nahi (ephemeral /tmp SQLite): har instance khaali DB
   se shuru hoti hai, migrate + demo seed lazmi hai.
2. DATABASE_URL hai (Neon PostgreSQL, permanent): pehli dafa khaali DB
   hoga, tables banani hongi aur demo seed ek dafa chalega. Us ke baad
   data permanent hai — Ali ki tabdeelian kabhi reset nahi honi chahiyein.

27 Dec 2026 live 500 se seekha (django_session does not exist):
- Neon pooled endpoint PgBouncer transaction mode hai. Session-level
  pg_advisory_lock wahan LEAK ho jata hai: lock ek server connection par
  lagta hai, wo connection pool mein wapas chala jata hai, unlock kisi
  aur connection se jata hai. Agar pehli koshish timeout par kat jaye to
  lock pool mein phansa rehta hai aur har agli instance
  pg_advisory_lock par atki rehti hai — migrate kabhi chalta hi nahi.
  Is liye advisory lock BILKUL nahi. Migrate har migration alag
  transaction mein commit karta hai, yani aadhi koshish ka progress
  mehfooz rehta hai aur agli koshish wahan se aage barhti hai. Seed
  idempotent hai (get_or_create), race par retry hai.
- Bootstrap failure KHAMOSHI se nahi nigalna. Har qadam log hota hai
  (print + traceback, Vercel runtime logs mein nazar aata hai) taake
  asal wajah fori dikhe.
- Import-time bootstrap fail/timeout ho jaye to middleware pehli
  request par dobara ensure_database chalata hai (core/middleware.py),
  site 500 par atki nahi rehti.

Tareeqa (har cold start, marker file sirf per-instance shortcut hai):
- `migrate` hamesha chalao: Django khud check karta hai, agar saari
  migrations lagi hui hain to ye no-op hai. Isi liye nayi migration
  naye deploy ke pehle cold start par khud lag jati hai. Migrate ke
  baad tasdeeq karo ke django_session table waqai hai.
- `seed_demo` sirf tab chalao jab DB waqai khaali ho. Faisla DB se hota
  hai, marker file se nahi: seed mukammal honay par DB mein ek sentinel
  group ban jata hai. Sentinel ho, ya pehle se users+tenants maujood hon
  (permanent data), to seed kabhi dobara nahi chalta — chahe demo users
  baad mein delete hi kyun na kar diye jayen.
- Marker sirf mukammal kamyabi par banta hai. Seed fail ho to tables
  bani rehti hain (migrate pehle commit ho chuka) aur agli koshish
  sirf seed dobara karegi.
"""
import os
import sys
import time
import traceback

from django.core.management import call_command
from django.db import connection

MARKER_PATH = "/tmp/.educore_bootstrapped"
LOCK_PATH = "/tmp/educore_bootstrap.lock"
SENTINEL_GROUP = "__educore_seeded__"


def _log(message):
    print(f"[educore-bootstrap] {message}", file=sys.stderr, flush=True)


def _seed_needed():
    """True sirf jab DB khaali ho (pehli dafa). Permanent data ho to False."""
    from django.contrib.auth.models import Group, User

    from . import models as m

    if Group.objects.filter(name=SENTINEL_GROUP).exists():
        return False
    if User.objects.exists() and m.Tenant.objects.exists():
        Group.objects.get_or_create(name=SENTINEL_GROUP)
        return False
    return True


def _mark_seeded():
    from django.contrib.auth.models import Group

    Group.objects.get_or_create(name=SENTINEL_GROUP)


def _run_with_retry(label, func, attempts=3):
    """Neon pooled connection kabhi kabhi band ho jata hai; taza
    connection ke saath dobara koshish karo. Har nakami log hoti hai."""
    last_exc = None
    for attempt in range(1, attempts + 1):
        started = time.monotonic()
        try:
            result = func()
        except Exception as exc:
            last_exc = exc
            _log(
                f"{label} attempt {attempt}/{attempts} FAILED "
                f"after {time.monotonic() - started:.1f}s: "
                f"{type(exc).__name__}: {exc}"
            )
            traceback.print_exc()
            try:
                connection.close()
            except Exception:
                pass
            if attempt < attempts:
                time.sleep(min(2 * attempt, 5))
        else:
            _log(f"{label} ok in {time.monotonic() - started:.1f}s")
            return result
    raise last_exc


def _migrate():
    call_command("migrate", run_syncdb=True, verbosity=0, interactive=False)
    tables = connection.introspection.table_names()
    if "django_session" not in tables:
        raise RuntimeError(
            "migrate ke baad bhi django_session table nahi bani "
            f"(kul {len(tables)} tables hain)"
        )


def ensure_database(marker_path=MARKER_PATH):
    """Migrate (hamesha, no-op agar current) + seed (sirf khaali DB par).

    Returns dict: {"migrated": bool, "seeded": bool, "skipped": bool}
    Nakami par exception uthata hai (log ke baad) aur marker nahi
    banata, taake agli cold start/request dobara koshish kare.
    """
    if os.path.exists(marker_path):
        return {"migrated": False, "seeded": False, "skipped": True}
    import fcntl

    with open(LOCK_PATH, "w") as lock_fh:
        fcntl.flock(lock_fh, fcntl.LOCK_EX)
        if os.path.exists(marker_path):
            return {"migrated": False, "seeded": False, "skipped": True}
        _log(
            f"ensure_database shuru (vendor={connection.vendor}, "
            f"database={connection.settings_dict.get('NAME')})"
        )
        try:
            _run_with_retry("migrate", _migrate)
            seeded = False
            if _seed_needed():
                def _seed():
                    try:
                        call_command("seed_demo", verbosity=0)
                    except Exception:
                        if _seed_needed():
                            raise
                    _mark_seeded()

                _run_with_retry("seed_demo", _seed)
                seeded = True
        except Exception:
            _log("ensure_database FAILED, marker nahi bana, agli koshish hogi")
            traceback.print_exc()
            raise
        with open(marker_path, "w") as fh:
            fh.write("ok")
        _log(f"ensure_database mukammal (seeded={seeded})")
        return {"migrated": True, "seeded": seeded, "skipped": False}

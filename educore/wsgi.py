import os

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "educore.settings")

from django.core.wsgi import get_wsgi_application

application = get_wsgi_application()


def _bootstrap_demo_db():
    """Cold-start bootstrap for Vercel's ephemeral filesystem.

    SQLite lives in /tmp (writable, per-instance). On a cold start the DB
    does not exist, so run migrations + the idempotent demo seed once,
    guarded by a file lock so concurrent cold starts don't collide.
    A marker file records completion; warm invocations skip instantly.
    """
    import fcntl

    marker = "/tmp/.educore_bootstrapped"
    if os.path.exists(marker):
        return
    try:
        with open("/tmp/educore_bootstrap.lock", "w") as lock_fh:
            fcntl.flock(lock_fh, fcntl.LOCK_EX)
            if os.path.exists(marker):
                return
            from django.core.management import call_command

            call_command("migrate", run_syncdb=True, verbosity=0, interactive=False)
            call_command("seed_demo", verbosity=0)
            with open(marker, "w") as fh:
                fh.write("ok")
    except Exception:
        # Never let bootstrap failure take the whole function down at import;
        # the app will surface DB errors per-request instead.
        pass


# Bootstrap (migrate+seed into ephemeral /tmp SQLite) runs ONLY while no
# permanent DATABASE_URL is configured. With PostgreSQL connected, data is
# permanent and must never be re-seeded on cold start.
if os.environ.get("EDUCORE_VERCEL") and not os.environ.get("DATABASE_URL"):
    _bootstrap_demo_db()

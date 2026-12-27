"""Legacy portal redirects.

Ali ka faisla (27 Dec 2026): Owner, Principal aur Admin ek hi banda hai,
Director role khatam. Purane /portal/owner/, /portal/principal/ aur
/portal/director/ links Admin portal par bhej diye jate hain taake purane
bookmarks na tooten — lekin un roles ka apna koi portal baqi nahi.
"""
import os
import re
import sys
import time
import traceback

from django.shortcuts import redirect


class BootstrapMiddleware:
    """Hifazati raasta: import-time bootstrap fail/timeout ho jaye to
    pehli request par ensure_database dobara chalao, taake site
    django_session-missing 500 par atki na rahe.

    Sirf Vercel par chalta hai (EDUCORE_VERCEL ya Vercel ka apna VERCEL
    env). Marker file maujood ho to fori guzar jata hai. Nakami log
    hoti hai aur is instance mein 20 second se pehle dobara koshish
    nahi hoti, taake DB band ho to har request latki na rahe.
    """

    _last_attempt = 0.0

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if os.environ.get("EDUCORE_VERCEL") or os.environ.get("VERCEL"):
            from .bootstrap import MARKER_PATH, ensure_database

            if not os.path.exists(MARKER_PATH):
                now = time.monotonic()
                if now - BootstrapMiddleware._last_attempt >= 20:
                    BootstrapMiddleware._last_attempt = now
                    try:
                        ensure_database()
                    except Exception:
                        print(
                            "[educore-bootstrap] middleware retry FAILED",
                            file=sys.stderr,
                            flush=True,
                        )
                        traceback.print_exc()
        return self.get_response(request)

LEGACY_PORTALS = {"owner", "principal", "director"}
SLUG_MAP = {"results": "exams"}  # director ka Results page admin mein Exams hai


class LegacyPortalRedirectMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        match = re.match(r"^/portal/(owner|principal|director)/([^/]*)(/.*)?$", request.path)
        if match:
            slug = SLUG_MAP.get(match.group(2), match.group(2))
            rest = match.group(3) or "/"
            if slug == "dashboard" or not slug:
                target = "/portal/admin/dashboard/"
            else:
                target = f"/portal/admin/{slug}{rest if rest != '/' else '/'}"
            query = request.META.get("QUERY_STRING", "")
            if query:
                target = f"{target}?{query}"
            return redirect(target)
        return self.get_response(request)

"""Legacy portal redirects.

Ali ka faisla (27 Dec 2026): Owner, Principal aur Admin ek hi banda hai,
Director role khatam. Purane /portal/owner/, /portal/principal/ aur
/portal/director/ links Admin portal par bhej diye jate hain taake purane
bookmarks na tooten — lekin un roles ka apna koi portal baqi nahi.
"""
import re

from django.shortcuts import redirect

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

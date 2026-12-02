"""Data for the site footer: origin, version/last update, contact."""
import datetime
import os

from django.conf import settings
from django.utils import timezone


def _updated_on():
    """Date of the deployed version: written to BUILD_DATE by the Render build, else newest source file."""
    build_file = settings.BASE_DIR / "BUILD_DATE"
    try:
        return datetime.date.fromisoformat(build_file.read_text().strip())
    except (OSError, ValueError):
        pass
    newest = 0.0
    for folder in ("accounts", "matches", "communities", "templates", "static"):
        for root, _dirs, files in os.walk(settings.BASE_DIR / folder):
            for f in files:
                newest = max(newest, os.path.getmtime(os.path.join(root, f)))
    return datetime.date.fromtimestamp(newest) if newest else None


UPDATED_ON = _updated_on()  # computed once per server start


def footer(request):
    from matches.models import SyncState

    last_sync = SyncState.objects.filter(key="football-data-ok").values_list("last_run", flat=True).first()
    return {
        "footer": {
            "version": settings.APP_VERSION,
            "updated_on": UPDATED_ON,
            "commit": os.environ.get("RENDER_GIT_COMMIT", "")[:7],
            "last_sync": timezone.localtime(last_sync) if last_sync else None,
            "repo_url": settings.REPO_URL,
            "course_name": settings.COURSE_NAME,
            "course_url": settings.COURSE_URL,
            "contact_email": settings.CONTACT_EMAIL,
            "team": settings.TEAM,
            "year": timezone.localdate().year,
        }
    }

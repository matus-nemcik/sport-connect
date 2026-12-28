from django.conf import settings
from django.db import migrations, models


def keep_latest(apps, schema_editor):
    """Before: one answer per group. After: one per user and match – keep the newest one."""
    Attendance = apps.get_model("communities", "Attendance")
    seen = set()
    for a in Attendance.objects.order_by("match_id", "user_id", "-updated_at", "-pk"):
        key = (a.match_id, a.user_id)
        if key in seen:
            a.delete()
        else:
            seen.add(key)


class Migration(migrations.Migration):
    dependencies = [
        ("communities", "0002_attendance"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RemoveConstraint(model_name="attendance", name="one_answer_per_match"),
        migrations.RunPython(keep_latest, migrations.RunPython.noop),
        migrations.RemoveField(model_name="attendance", name="community"),
        migrations.AddConstraint(
            model_name="attendance",
            constraint=models.UniqueConstraint(fields=("match", "user"), name="one_answer_per_user_match"),
        ),
    ]

from django.db import migrations


def rename(apps, schema_editor):
    apps.get_model("matches", "League").objects.filter(code="PD").update(name="La Liga")


class Migration(migrations.Migration):
    dependencies = [("matches", "0002_betcomment")]
    operations = [migrations.RunPython(rename, migrations.RunPython.noop)]

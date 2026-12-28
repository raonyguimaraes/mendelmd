"""Site 1 was still Django's default example.com, which allauth puts into account emails."""
from django.conf import settings
from django.db import migrations


def forwards(apps, schema_editor):
    Site = apps.get_model("sites", "Site")
    site_id = getattr(settings, "SITE_ID", 1)
    if not Site.objects.filter(id=site_id).exists():
        # fresh DB: create it now, so django.contrib.sites does not add example.com after migrate
        Site.objects.create(id=site_id, domain="mendelmd.org", name="Mendel,MD")
        return
    Site.objects.filter(id=site_id, domain="example.com").update(domain="mendelmd.org", name="Mendel,MD")


def backwards(apps, schema_editor):
    Site = apps.get_model("sites", "Site")
    Site.objects.filter(id=getattr(settings, "SITE_ID", 1), domain="mendelmd.org").update(
        domain="example.com", name="example.com")


class Migration(migrations.Migration):
    dependencies = [
        ("settings", "0001_initial"),
        ("sites", "0002_alter_domain_unique"),
    ]
    operations = [migrations.RunPython(forwards, backwards)]

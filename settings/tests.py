from django.contrib.sites.models import Site
from django.test import TestCase, override_settings

from allauth.socialaccount.models import SocialApp


@override_settings(ALLOWED_HOSTS=["testserver", "mendelmd.org"])
class LoginPageGoogleButtonTest(TestCase):
    """The Google button used to point at /accounts/google/login/ even with no Google app configured: a 500."""

    def test_no_google_button_without_app(self):
        r = self.client.get("/accounts/login/")
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, 'id="google_login"')

    def test_google_button_with_app(self):
        app = SocialApp.objects.create(provider="google", name="Google", client_id="x", secret="y")
        app.sites.add(Site.objects.get_current())
        r = self.client.get("/accounts/login/")
        self.assertContains(r, 'id="google_login"')
        self.assertContains(r, "/accounts/google/login/")


class RobotsTxtTest(TestCase):
    def test_robots_txt(self):
        r = self.client.get("/robots.txt")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "text/plain")
        self.assertIn("Disallow: /", r.content.decode())
        self.assertIn("Allow: /$", r.content.decode())


class SiteMigrationTest(TestCase):
    def test_site_is_mendelmd(self):
        site = Site.objects.get_current()
        self.assertEqual((site.domain, site.name), ("mendelmd.org", "Mendel,MD"))


class DockerSettingsSecretsTest(TestCase):
    """Production settings must take SECRET_KEY and DB_PASSWORD from the environment, never a repo default."""

    def _load(self, env):
        import importlib
        import os
        import sys
        from unittest import mock
        sys.modules.pop('mendelmd.local_settings_docker', None)
        with mock.patch.dict(os.environ, env):
            for name in ('SECRET_KEY', 'DB_PASSWORD'):
                if name not in env:
                    os.environ.pop(name, None)
            return importlib.import_module('mendelmd.local_settings_docker')

    def test_missing_secret_key_refuses_to_start(self):
        from django.core.exceptions import ImproperlyConfigured
        with self.assertRaisesMessage(ImproperlyConfigured, 'SECRET_KEY'):
            self._load({'DB_PASSWORD': 'x'})

    def test_missing_db_password_refuses_to_start(self):
        from django.core.exceptions import ImproperlyConfigured
        with self.assertRaisesMessage(ImproperlyConfigured, 'DB_PASSWORD'):
            self._load({'SECRET_KEY': 'x'})

    def test_values_come_from_env(self):
        mod = self._load({'SECRET_KEY': 'k-from-env', 'DB_PASSWORD': 'p-from-env'})
        self.assertEqual(mod.SECRET_KEY, 'k-from-env')
        self.assertEqual(mod.DATABASES['default']['PASSWORD'], 'p-from-env')
